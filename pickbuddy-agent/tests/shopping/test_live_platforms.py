"""Public-page structure and opt-in marketplace search, without external traffic."""

import asyncio
import re

import httpx
import pytest

from buddy.agent import config
from buddy.agent.harness.guard import Gate, Policy
from buddy.shopping.sources import ToolManager, fetch, marketplaces
from buddy.shopping.sources import web as search
from buddy.shopping.sources.extract import article, candidates, document, product
from buddy.shopping.sources.planning import detail_url, plan
from scripts.live_search import collect


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    for keys in marketplaces.KEYS.values():
        for key in keys:
            monkeypatch.delenv(key, raising=False)

    async def reject(*args, **kwargs):
        pytest.fail("unexpected network request")

    monkeypatch.setattr(fetch, "read", reject)
    monkeypatch.setattr(httpx.AsyncClient, "post", reject)
    monkeypatch.setattr(
        marketplaces, "GATES", {s: Gate(Policy()) for s in marketplaces.SERVICES}
    )


@pytest.mark.parametrize(
    "site,link",
    [
        ("淘宝", "https://item.taobao.com/item.htm?id=123"),
        ("拼多多", "https://mobile.yangkeduo.com/goods.html?goods_id=456"),
        ("小红书", "https://www.xiaohongshu.com/explore/abc123"),
        ("知乎", "https://zhuanlan.zhihu.com/p/123"),
    ],
)
def test_card_does_not_steal_neighbour_title(site, link):
    (task,) = plan(site + " 索尼耳机")
    other = link.replace("123", "666").replace("456", "888")
    raw = f'<section class="feed-card"><a href="{link}"><img></a><h3>索尼耳机</h3></section><section><a href="{other}"></a><h3>相机</h3></section>'
    assert candidates(task, site, document(raw), task.entry(site)) == [link]
    assert (
        candidates(
            task,
            site,
            document(raw.replace("</section><section>", "")),
            task.entry(site),
        )
        == []
    )


def test_sku_and_visible_price_same_block():
    (task,) = plan("淘宝 iPhone 16 256GB 价格")
    html = """<main><h1>iPhone 16</h1><div class="skuItemSelected-1">256GB</div>
    <section class="priceWrapper"><span class="highlightPrice-x">￥2999<span>.</span>50</span></section>
    <span class="shopName-a">手机店</span></main><footer>￥1</footer>"""
    (row,) = product(
        task, "淘宝", document(html), "https://item.taobao.com/item.htm?id=12"
    )
    assert row["price_cents"] == 299950
    assert not product(
        task, "淘宝", document(html.replace("<span class=", "新客价<span class=")), "u"
    )
    assert detail_url(
        "https://item.taobao.com/item.htm?skuId=19&track=a&id=12", "淘宝"
    ).endswith("id=12&skuId=19")


def test_answer_and_note_are_scoped():
    (task,) = plan("知乎 索尼耳机户外通话")
    raw = """<title>知乎</title><h1>索尼耳机</h1>
    <article class="AnswerItem" data-answer-id="1"><p class="RichContent-inner">我在户外通话很清楚。</p></article>
    <article class="AnswerItem" data-answer-id="2"><p class="RichContent-inner">我在户外通话有杂音。</p></article>"""
    (row,) = article(
        task, "知乎", document(raw), "https://www.zhihu.com/question/20/answer/2"
    )
    assert row["excerpt"] == "我在户外通话有杂音。"
    assert not article(
        task, "知乎", document(raw), "https://www.zhihu.com/question/20/answer/3"
    )
    (task,) = plan("小红书 索尼耳机户外通话")
    note = """<title>小红书</title><div class="note-content"><header class="author">私密作者</header><h1 id="detail-title">索尼耳机</h1><div id="detail-desc">我用了三周，户外通话不稳定。</div><div class="comment-list">我户外通话非常好。</div></div>"""
    (row,) = article(
        task, "小红书", document(note), "https://www.xiaohongshu.com/explore/abcd"
    )
    assert row["excerpt"] == "我用了三周，户外通话不稳定。"


def response(name):
    if name == "淘宝":
        return {
            "tbk_dg_material_optional_upgrade_response": {
                "result_list": {
                    "map_data": [
                        {
                            "item_id": "opaque",
                            "item_basic_info": {
                                "title": "iPhone 16 256GB",
                                "shop_title": "甲店",
                            },
                            "publish_info": {
                                "click_url": "https://example.org/a?track=private"
                            },
                            "price_promotion_info": {
                                "zk_final_price": "4399.90",
                                "final_promotion_price": "1.00",
                            },
                        }
                    ]
                }
            }
        }
    return {
        "goods_search_response": {
            "goods_list": [
                {
                    "goods_id": 345,
                    "goods_name": "iPhone 16 256GB",
                    "mall_name": "乙店",
                    "min_normal_price": 430090,
                    "min_group_price": 380060,
                    "coupon_discount": 50000,
                },
                {
                    "goods_id": 346,
                    "goods_name": "iPhone 16 128GB",
                    "mall_name": "丙店",
                    "min_group_price": 1,
                },
            ]
        }
    }


@pytest.mark.parametrize("name", ["淘宝", "拼多多"])
async def test_optional_api(monkeypatch, name):
    async def blocked(*args):
        raise fetch.Stop("限制访问")

    monkeypatch.setattr(search, "crawl", blocked)
    query = "iPhone 16 256GB 价格"
    missing = await collect(query, [name], market_api=True)
    assert missing["coverage"][marketplaces.SERVICES[name]] == "未配置凭据"
    for key in marketplaces.KEYS[name]:
        monkeypatch.setenv(key, "private")
    assert not (await collect(query, [name]))["sources"]
    assert not (await collect(query + " 实时到手价", [name], market_api=True))[
        "sources"
    ]
    calls = []

    async def post(self, url, *, data):
        assert re.fullmatch("[0-9A-F]{32}", data["sign"])
        assert "private" not in url and "138" not in (data.get("q") or data["keyword"])
        calls.append(url)
        return httpx.Response(
            200, request=httpx.Request("POST", url), json=response(name)
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    answer = await collect(query + " 13812345678", [name], market_api=True)
    (row,) = answer["sources"]
    assert len(calls) == 1 and "private" not in str(answer)
    assert "price_cents" not in row
    if name == "淘宝":
        assert row["reference_prices_cents"] == {"活动展示价": 439990}
        assert row["link_type"] == "平台搜索"
    else:
        assert row["reference_prices_cents"] == {"单买起价": 430090, "拼单起价": 380060}
        assert row["url"].endswith("goods_id=345")


async def test_leads_do_not_block_fallback_when_price_requested(monkeypatch):
    calls = []

    async def empty(*args):
        return []

    async def official(task, name, begin):
        begin({})
        await asyncio.sleep(0.02)
        calls.append("official")
        return marketplaces.parse_results(task, name, response(name))

    async def tavily(*args):
        calls.append("tavily")
        return []

    monkeypatch.setattr(search, "crawl", empty)
    monkeypatch.setattr(marketplaces, "lookup", official)
    monkeypatch.setattr(marketplaces, "configured", lambda _: True)
    monkeypatch.setenv("TAVILY_API_KEY", "test")
    monkeypatch.setattr(search, "tavily", tavily)
    monkeypatch.setattr(search, "SEARCH", Gate(Policy()))
    for query, expected in [("价格", ["official", "tavily"]), ("找商品", ["official"])]:
        calls.clear()
        (task,) = plan("iPhone 16 256GB " + query, ["淘宝"])
        session = ToolManager(
            config.defaults(),
            {"search_products": Gate(Policy())},
            lambda: None,
            lambda _: None,
            True,
        )
        assert await session.run(task)
        assert calls == expected


def test_supplied_page_does_not_claim_live_access():
    from scripts.live_search import supplied_page

    raw = '<title>小红书</title><h1 id="detail-title">索尼耳机</h1><div id="detail-desc">我使用后发现户外通话有明显风噪。</div>'.encode()
    url = "https://www.xiaohongshu.com/explore/ab1234?track=private"
    result = supplied_page("索尼耳机户外通话", [], url, raw)
    assert "未联网核实" in str(result)
    assert "private" not in str(result)
    assert result["sources"][0]["excerpt"] == "我使用后发现户外通话有明显风噪。"
    assert not supplied_page("索尼耳机户外通话", ["知乎"], url, raw)["sources"]
    assert not supplied_page(
        "索尼耳机户外通话", [], url, b'<input type="password">' + raw
    )["sources"]


async def test_block_page_never_renders(monkeypatch):
    reader = fetch.Reader(lambda: None)

    async def permit(*args):
        return 2

    async def page(*args):
        return "text/html", '<div id="root">登录后查看</div>'.encode(), ""

    monkeypatch.setattr(reader, "permitted", permit)
    monkeypatch.setattr(reader, "get", page)
    (task,) = plan("小红书索尼耳机")
    with pytest.raises(fetch.Stop, match="验证"):
        await reader.page(task, "小红书", task.entry("小红书"))
    assert reader.renders == 2
