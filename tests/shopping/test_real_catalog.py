from buddy.admin import catalog as business
from buddy.agent.runtime import Runtime
from buddy.chat import presentation as public
from buddy.chat import runs
from buddy.shopping import catalog
from buddy.shopping import demo as seed_catalog
from buddy.shopping import domain as shopping
from scripts import seed_real
from tests.support import action, submit, temporary_database


def test_real_batch():
    with temporary_database():
        seed_catalog.seed()
        old = runs.read(submit("看看青禾 2 手机"))
        assert seed_real.seed() == {"demo_products": 60, "demo_skus": 60}
        assert not any(seed_real.seed().values())
        data = business.directory()
        assert len(data["products"]) == 60
        assert not data["reviews"] and not data["offers"]
        for p in data["products"]:
            assert p["source_url"].startswith("https://")
            for name in [p["model"], *p["aliases"]]:
                assert catalog.named(data["products"], name) == [p["model"]], name
        assert catalog.named(data["products"], "R55 和 Pixel 70") == []
        for query, expected in [
            ("Pixel 7 Pro 和 Pixel 7", ["Pixel 7 Pro", "Pixel 7"]),
            ("对比理光GR3x和GR III", ["GR IIIx", "GR III"]),
            ("对比 iPhone16 Pro Max 和 iPhone 16", ["iPhone 16 Pro Max", "iPhone 16"]),
            ("石头P10", ["P10"]),
        ]:
            run = runs.read(submit(query))
            rows = shopping.execute("search_products", {}, run)
            assert [p["model"] for p in rows] == expected
            specs = [p["spec"] for p in rows]
            for tool in ("search_reviews", "calculate_offers"):
                assert shopping.execute(tool, {"specs": specs}, run) == []
        assert shopping.execute("search_products", {}, old)[0]["batch"] == "demo01"
        for key in ("real01-google-pixel-7", "demo01-phone-04-s1"):
            detail = business.catalog_item("products", key, lambda rows: {})
            assert detail["record"]["batch"] == key.split("-")[0]


async def test_short_model_clarification():
    async def unexpected(*_):
        raise AssertionError("先确认具体型号")

    with temporary_database():
        seed_real.seed()
        for query, count, reply, model in [
            ("XM5 户外对方听不清我", 2, "头戴的", "WH-1000XM5"),
            ("Air M3 值得买吗", 4, "13 英寸平板", "iPad Air 13 英寸 M3"),
            ("MacBook Air M3", 2, "15寸", "MacBook Air 15 英寸 M3"),
        ]:
            rid = submit(query)
            await Runtime(shopping, unexpected).run(rid)
            r = runs.read(rid)
            assert r["state"] == "WaitingUser" and not r["tools"]
            assert model in r["question"] and len(r["catalog"]["choices"]) == count
            assert shopping.execute("search_products", {}, r) == []
            submit(reply, r["sid"], r["version"], "b", rid)
            rows = shopping.execute("search_products", {}, runs.read(rid))
            assert [p["model"] for p in rows] == [model]


async def test_unpriced_comparison():
    async def agent(system, ctx):
        if shopping.ROOT in system:
            if not ctx["已执行"]:
                return action(
                    "DELEGATE", jobs={shopping.PRODUCT: "对比", shopping.REVIEW: "口碑"}
                )
            refs = [x["id"] for x in ctx["已有证据"]]
            return action(text="EOS R5 与 R50 感应器尺寸不同，暂无报价。", refs=refs)
        if not ctx["已执行"]:
            return action(
                "CALL_TOOL",
                tool="search_products"
                if shopping.PRODUCT in system
                else "search_reviews",
            )
        return action(text="已核查")

    with temporary_database():
        seed_real.seed()
        rid = submit("对比佳能 R5 和 EOS R50，预算5000元")
        await Runtime(shopping, agent).run(rid)
        view = public.snapshot(runs.read(rid))
        assert view["status"] == "Completed" and not view["gaps"]
        assert view["result"]["text"].startswith("EOS R5 与 R50")
        assert not view["result"]["recommend"] and view["result"]["difference"] is None
        assert len(view["cards"]) == len(view["result"]["refs"]) == 2
        assert all(c["total"] is None and c["source_url"] for c in view["cards"])
