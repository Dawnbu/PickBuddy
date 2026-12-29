from types import SimpleNamespace

import pytest


@pytest.fixture
def online(monkeypatch):
    monkeypatch.setenv("PB_INTERNAL", "test")
    monkeypatch.setenv("PB_DISABLE_MODEL_ENV", "1")
    monkeypatch.setenv("JUSTONEAPI_TOKEN", "fixture")
    from market import research
    from market.product_sources.justone_jd import client

    def unexpected(*a, **kw):
        raise AssertionError("unexpected source")

    monkeypatch.setattr(research, "recall", lambda *args: [])
    monkeypatch.setattr(research.discovery, "technical", unexpected)
    monkeypatch.setattr(client, "request", unexpected)
    return research


def session(module, text):
    m = module.Market({"uid": 12, "question": text, "params": {}, "online": True}, "")
    m.routes = [
        module.product_sources.Route(
            module.product_sources.REGISTRY["jd.justoneapi"], 3
        )
    ]
    m.memory = SimpleNamespace(avoid=[], no_in_ear=False)
    return m


def call(m, tool, query=""):
    r = {"gaps": [], "evidence": {}}
    args = m.tool_args(r, {}, tool, {"query": query})
    items = m.execute(tool, args, r)
    m.observe(r, {"observations": []}, items, {"tool": tool, "args": args})
    return items


@pytest.mark.parametrize("direct", [True, False])
def test_jd_candidates(online, monkeypatch, direct):
    calls = []
    sku = "123456789123"
    url = f"https://item.jd.com/{sku}.html"

    async def respond(path, charge, **kwargs):
        calls.append(path)
        item = {
            "id": sku,
            "num_iid": sku,
            "landUrl": url,
            "detail_url": url,
            "title": "蓝牙耳机 A",
            "shopName": "店铺",
            "nick": "店铺",
            "price": "89.90",
        }
        return item if direct else {"products": [item, item, {**item, "id": "999999"}]}

    monkeypatch.setattr(online.product_sources.justone_jd.client, "request", respond)
    m = session(online, url if direct else "推荐百元蓝牙耳机")
    assert len(call(m, "search_products", "蓝牙耳机")) == 1
    assert call(m, "calculate_offers")[0]["price"] == 8990
    assert m.products[0]["url"] == url
    assert len(call(m, "search_products", "蓝牙耳机 轻便")) == 1
    assert calls == ["jd/get-item-detail/v3" if direct else "jd/search-item-list/v1"]
    assert online.discovery.observations(m)[0]["studied"]


def test_reviews_do_not_leave_platform(online):
    m = session(online, "小红书和知乎里大家的耳机使用体验怎么样")
    assert m.only_knowledge
    assert call(m, "search_reviews", "耳机") == []
    with pytest.raises(ValueError):
        call(m, "search_products", "耳机")


def test_timeout_does_not_repeat_paid_lookup(online, monkeypatch):
    import asyncio

    requests = []

    async def slow(path, charge, **params):
        requests.append(path)
        await asyncio.sleep(2)

    monkeypatch.setattr(online.product_sources.justone_jd.client, "request", slow)
    m = session(online, "推荐耳机")
    r = {"gaps": [], "agent": {"tool_policies": {"search_products": {"timeout": 0.55}}}}
    assert not m.execute("search_products", {"query": "耳机"}, r)
    assert not call(m, "search_products", "蓝牙耳机")
    assert requests == ["jd/search-item-list/v1"]
    assert "超时" in r["gaps"][0]


def test_private_terms_never_reach_provider(online):
    m = session(online, "只查站内，推荐耳机，核对兼容性")
    assert not m.technical
    with pytest.raises(ValueError):
        call(m, "search_products", "耳机")
    for word in ["alice@example.org", "耳机 13900000000", "https://example.org"]:
        with pytest.raises(ValueError):
            call(session(online, "推荐耳机"), "search_products", word)


def test_technical_evidence(online, monkeypatch):
    calls = []

    def web(q):
        calls.append(q)
        return [
            {
                "id": "web-1",
                "url": "https://example.org/manual",
                "title": "要求",
                "excerpt": "内存",
                "relation": "专业",
            }
        ]

    monkeypatch.setattr(online.discovery, "technical", web)
    m = session(online, "运行软件配置要求及实际用户体验")
    assert not call(m, "search_reviews", "软件规格")
    m = session(online, "运行软件配置要求及实际用户体验")
    m.web_enabled = True
    for _ in range(2):
        assert call(m, "search_reviews", "软件规格")[0]["id"] == "web-1"
    assert call(m, "get_review_detail")[0]["title"] == "要求"
    assert calls == ["软件规格"]
    assert m.grants == {}


def test_provider_error_has_no_catalog_fallback(online, monkeypatch):
    async def empty(*a, **kw):
        raise online.discovery.Stop("账户余额不足（601）")

    monkeypatch.setattr(online.product_sources.justone_jd.client, "request", empty)
    m = session(online, "推荐耳机")
    assert not call(m, "search_products", "耳机")
    assert "601" in m.source_errors[0]


@pytest.mark.asyncio
async def test_jd_runtime_with_stubbed_model(online, monkeypatch):
    import json

    m = session(online, "推荐耳机")
    m.display_model = "fixture"
    sku = "123456789123"

    async def jd(*args, **kwargs):
        return {
            "products": [
                {
                    "id": sku,
                    "landUrl": f"https://item.jd.com/{sku}.html",
                    "title": "蓝牙耳机",
                    "price": "69.00",
                }
            ]
        }

    monkeypatch.setattr(online.product_sources.justone_jd.client, "request", jd)
    actions = iter(
        [
            {"action": "DELEGATE", "jobs": {"Product Search": "查询京东耳机"}},
            {
                "action": "CALL_TOOL",
                "tool": "search_products",
                "args": {"query": "耳机"},
            },
            {
                "action": "CALL_TOOL",
                "tool": "calculate_offers",
                "args": {"ids": ["p1"]},
            },
            {"action": "FINISH", "text": "已查到商品价格"},
            {"action": "FINISH", "text": "蓝牙耳机售价69元", "recommend": ["p1"]},
        ]
    )

    async def model(system, context):
        return json.dumps(next(actions)), 30

    store = online.Transient(
        "rid", m.q, online.ROOT, online.defaults(), lambda: None, lambda status: None
    )
    await online.Runtime(m, model, store=store).run("rid")
    assert store.state["state"] == "Completed", store.state["gaps"]
    assert store.state["result"]["products"][0]["sku"] == sku


def test_alternate_adapter_and_limit(online, monkeypatch):
    from market.product_sources.base import Offer

    class Stub:
        platform = "fixture"
        label = "测试平台"
        credential = "FIXTURE_KEY"

        def identify(self, text):
            return None

        async def search(self, keyword):
            assert keyword == "耳机"
            return [
                Offer(
                    str(i),
                    "测试耳机",
                    "头戴",
                    "品牌店",
                    9900,
                    f"https://example.org/{i}",
                )
                for i in range(2)
            ]

    monkeypatch.setenv("FIXTURE_KEY", "test-secret")
    m = session(online, "推荐耳机")
    m.routes = [online.product_sources.Route(Stub(), 1)]
    items = call(m, "search_products", "耳机")
    assert len(items) == 1 and len(m.snapshots) == 2
    assert call(m, "calculate_offers")[0]["url"] == "https://example.org/0"
    assert "fixture" not in str(online.planning.brief(items[0]))
    assert "test-secret" not in str(items)
    m = session(online, "推荐耳机")
    m.routes = []
    assert call(m, "search_products", "耳机") == []
    assert "已关闭" in m.source_errors[-1]


def test_unregistered_source_is_rejected(online):
    from fastapi import HTTPException

    with pytest.raises(HTTPException):
        online.product_sources.update(
            None, {"id": "unknown", "enabled": True, "limit": 2}
        )
    with pytest.raises(HTTPException):
        online.product_sources.update(
            None,
            {
                "id": "jd.justoneapi",
                "enabled": True,
                "limit": 1,
                "url": "https://example.org",
            },
        )


def test_price_only_prefers_requested_model_before_limit(online, monkeypatch):
    async def jd(*args, **kwargs):
        return {"products": [
            {"id": str(i), "title": title, "price": "139.90",
             "landUrl": f"https://item.jd.com/{i}.html"}
            for i, title in enumerate(["罗技 G304X", "罗技 G304 紫色"], 1000000)
        ]}

    monkeypatch.setattr(online.product_sources.justone_jd.client, "request", jd)
    m = session(online, "罗技 G304 多少钱？只查商品价格，不用看评测")
    assert set(m.missing_jobs({}, 0)) == {online.PRODUCT}
    m.routes = [online.product_sources.Route(m.routes[0].source, 1)]
    call(m, "search_products", "罗技 G304")
    product, = call(m, "calculate_offers")
    assert product["model"] == "罗技 G304 紫色"
    assert online.planning.brief(product)["商品价格"] == 139.9


def test_valid_offer_without_review_still_shows_price(online, monkeypatch):
    from buddy.agent.actions import Action

    async def jd(*args, **kwargs):
        return {"products": [{
            "id": "123456789", "landUrl": "https://item.jd.com/123456789.html",
            "title": "蓝牙耳机 A", "price": "89.90",
        }]}

    monkeypatch.setattr(online.product_sources.justone_jd.client, "request", jd)
    m = session(online, "预算 100 元，买蓝牙耳机")
    m.display_model = "fixture"
    call(m, "search_products", "蓝牙耳机")
    m.sources = [{"id": "web-1", "title": "无关的参数文章"}]
    action = Action(action="FINISH", text="这款适合预算有限的通勤用户。", recommend=["p1"])
    answer = m.finish({"gaps": []}, action)
    assert answer["text"].startswith("蓝牙耳机 A，售价 89.9 元。")
    assert online.discovery.observations(m)[0]["studied"]
    assert not answer["sources"]
    action.text = "售价 89.9 元，低于预算 10.1 元。"
    assert m.finish({"gaps": []}, action)["text"] == action.text
    action.text = "售价 59 元。"
    with pytest.raises(ValueError, match="价格引用与工具不符"):
        m.finish({"gaps": []}, action)
    action.refs = ["post-999"]
    with pytest.raises(ValueError, match="未知引用"):
        m.finish({"gaps": []}, action)


def test_same_sku_across_channels_keeps_each_price_and_link(online, monkeypatch):
    from buddy.agent.actions import Action
    from market.product_sources.base import Offer

    m = session(online, "这款耳机在哪买更划算？")
    m.display_model = "fixture"
    monkeypatch.setenv("FIXTURE_KEY", "test")

    def route(platform, label, cents):
        async def search(keyword):
            return [Offer("101", "同款耳机", "黑色", "品牌店", cents, f"https://{platform}.example/101")]

        source = SimpleNamespace(
            platform=platform, label=label, credential="FIXTURE_KEY",
            identify=lambda _: None, search=search,
        )
        return online.product_sources.Route(source, 1)

    m.routes = [route("alpha", "甲商城", 19900), route("beta", "乙商城", 16800)]
    call(m, "search_products", "耳机")
    context = m.context({"gaps": [], "batches": 1}, {"role": online.ROOT, "goal": m.q, "observations": []})
    offers = context["已核价商品"]
    assert [(p["渠道"], p["商品价格"]) for p in offers] == [("甲商城", 199), ("乙商城", 168)]
    for role in (online.ROOT, online.PRODUCT):
        prompt = m.instruction(role, {})
        assert all(name not in prompt for name in ("京东", "甲商城", "乙商城", "参考价"))
    action = Action(action="FINISH", text="乙商城卖 168 元，比甲商城便宜 31 元。", recommend=["p2", "p1"])
    answer = m.finish({"gaps": []}, action)
    assert answer["text"] == action.text
    assert [(p["channel"], p["price"], p["url"]) for p in answer["products"]] == [
        ("乙商城", 16800, "https://beta.example/101"),
        ("甲商城", 19900, "https://alpha.example/101"),
    ]


def test_only_top_pick_named_keeps_other_eligible_offers(online, monkeypatch):
    from buddy.agent.actions import Action

    async def jd(*args, **kwargs):
        return {"products": [
            {"id": str(sku), "title": f"蓝牙耳机 {sku}", "price": str(price),
             "landUrl": f"https://item.jd.com/{sku}.html"}
            for sku, price in enumerate([89, 150, 69, 99, 90], 1000000)
        ]}

    monkeypatch.setattr(online.product_sources.justone_jd.client, "request", jd)
    m = session(online, "预算 100 元，帮我选耳机")
    m.display_model = "fixture"
    call(m, "search_products", "耳机")
    action = Action(action="FINISH", text="我会选 69 元的这款。", recommend=["p3"])
    answer = m.finish({"gaps": []}, action)
    assert [p["price"] for p in answer["products"]] == [6900, 8900, 9900]
    assert [p["id"] for p in m.products] == ["p3"]
    assert m.studied == ["p3"]
