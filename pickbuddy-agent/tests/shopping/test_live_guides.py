"""Offline examples. All hosts and page contents are synthetic within these tests."""

from dataclasses import replace

import pytest

from buddy.shopping.sources import fetch, jd
from buddy.shopping.sources import web as search
from buddy.shopping.sources.extract import document
from buddy.shopping.sources.planning import JD_GUIDE, plan
from scripts.live_search import collect

URL = "https://dir.jd.com/guide/test-1"
ITEM = "https://item.jd.com/1234567890.html"
QUERY = "iPhone 16 512GB 参考价"


def page(model="iPhone 16 512GB", amount="¥5,000.25", url=ITEM):
    return document(f"""<article><p class="article-dates">更新于 2026年10月10日</p>
    <table><tr><th>型号</th><th>参考价</th><th>来源</th></tr>
    <tr><td>{model}</td><td>{amount}</td><td><a href="{url}?utm_source=test">商品</a></td></tr>
    </table></article>""")


def test_reference_is_not_a_quote():
    (t,) = plan(QUERY, ["京东"])
    (row,) = jd.references(t, page(), URL)
    assert row["url"] == URL and row["product_url"] == ITEM
    assert row["reference_cents"] == 500025 and "price_cents" not in row
    assert "非实时" in row["excerpt"]
    assert not jd.references(replace(t, budget=500000), page(), URL)


@pytest.mark.parametrize(
    "item",
    [
        {"model": "iPhone 16 Pro Max 512GB"},
        {"model": "iPhone 16e 512GB"},
        {"model": "iPhone 16 256GB"},
        {"model": "iPhone 16 512GB 准新品"},
        {"url": "https://item.jd.com.example/100.html"},
        {"amount": "¥100起"},
    ],
)
def test_reject_misleading_guides(item):
    (t,) = plan(QUERY, ["京东"])
    assert not jd.references(t, page(**item), URL)


async def test_guide_pipeline(monkeypatch):
    seen = []

    async def get(self, task, site, url):
        seen.append(url)
        if site == "京东":
            raise fetch.Stop("访问规则待核实")
        assert site == JD_GUIDE
        if url == URL:
            return page(), url
        return (
            document(f"""<a data-qidian-event="geo_article_card_click" href="/guide/other"><span class="feed-heading">iPhone 16 系列概览</span></a>
            <a data-qidian-event="geo_article_card_click" href="{URL}"><span class="feed-heading">iPhone 16 选购</span></a>"""),
            url,
        )

    async def reject(*args):
        pytest.fail("must not call Tavily")

    monkeypatch.setattr(fetch.Reader, "page", get)
    monkeypatch.setattr(search, "tavily", reject)
    res = await collect(QUERY, ["京东"])
    assert res["sources"][0]["product_url"] == ITEM
    assert len(seen) == 3 and seen[-1] == URL
    seen.clear()
    assert (await collect(QUERY + " " + URL, ["京东"]))["sources"]
    assert seen == [URL]
    seen.clear()
    assert not (await collect("京东 iPhone 16 实时到手价", []))["sources"]
    assert len(seen) == 1 and "dir.jd.com" not in seen[0]


async def test_allow_only_published_paths(monkeypatch):
    reader = fetch.Reader(lambda: None)

    async def robots(url, **kwargs):
        return "text/plain", b"User-agent: *\nDisallow: /preview\nAllow: /", ""

    monkeypatch.setattr(reader, "get", robots)
    assert await reader.permitted(JD_GUIDE, URL) >= 2
    for link in (
        "https://dir.jd.com/api/private",
        "https://dir.jd.com/guide/../private",
        URL + "?token=1",
        "https://dir.jd.com/preview",
    ):
        with pytest.raises(fetch.Stop):
            await reader.permitted(JD_GUIDE, link)


async def test_zhihu_optional_first_party_search(monkeypatch):
    import httpx

    from buddy.shopping.sources import zhihu

    calls = []

    async def restricted(*args):
        raise fetch.Stop("限制访问")

    async def response(self, url, *, headers, params):
        assert url == zhihu.ENDPOINT
        assert params["Count"] == 3 and "13812345678" not in params["Query"]
        assert headers["Authorization"] == "Bearer local-test"
        assert headers["X-Request-Timestamp"].isdigit()
        calls.append(1)
        sample = {
            "Title": "索尼耳机通话",
            "ContentType": "Answer",
            "ContentText": "我实测户外通话时仍然有风噪。",
            "Url": "https://www.zhihu.com/question/123/answer/456?track=1",
            "AuthorName": "private",
        }
        return httpx.Response(
            200,
            request=httpx.Request("GET", url),
            json={
                "Code": 0,
                "Data": {"Items": [dict(sample, Url="https://evil.example/a"), sample]},
            },
        )

    monkeypatch.setenv("ZHIHU_ACCESS_SECRET", "local-test")
    monkeypatch.setattr(search, "crawl", restricted)
    monkeypatch.setattr(httpx.AsyncClient, "get", response)
    q = "索尼耳机户外通话 13812345678"
    assert not (await collect(q, ["知乎"]))["sources"]
    assert not calls
    result = await collect(q, ["知乎"], zhihu_api=True)
    (row,) = result["sources"]
    assert len(calls) == 1 and row["url"].endswith("/456")
    assert "private" not in str(result) and "local-test" not in str(result)


def test_category_in_guide_heading_only():
    t = replace(
        plan("耳机", ["京东"])[0], category="耳机", terms=("耳机",), budget=10000
    )
    doc = document(f"""<article><h1>入耳式蓝牙耳机怎么选</h1><p class="article-dates">更新于 2026年10月10日</p>
    <table><tr><th>型号</th><th>参考价</th><th>核心特点</th><th>适合人群</th><th>京东链接</th></tr>
    <tr><td>甲 A1</td><td>¥89</td><td>入耳式、低延迟</td><td>听歌</td><td><a href="{ITEM}">商品</a></td></tr>
    <tr><td>乙 B2</td><td>¥129</td><td>半入耳</td><td>会议</td><td><a href="{ITEM}">商品</a></td></tr>
    </table></article>""")
    (row,) = jd.references(t, doc, URL)
    assert row["title"] == "甲 A1" and row["reference_cents"] == 8900
    assert "入耳式、低延迟" in row["excerpt"] and "听歌" in row["excerpt"]
    assert "半入耳" not in row["excerpt"]
    assert not jd.references(replace(t, terms=("耳机", "B2")), doc, URL)
    assert not jd.references(replace(t, category="手机", terms=("手机",)), doc, URL)
    doc.h1.string = "乙 B2 蓝牙耳机"
    assert not jd.references(replace(t, terms=("B2",)), doc, URL)


def test_rank_guide_with_coordinator_preferences_even_in_compound_queries():
    t = replace(
        plan("耳机", ["京东"])[0],
        category="耳机",
        terms=("耳机",),
        query="无线蓝牙入耳式耳机 音量 音质",
        ranking_terms=("入耳式", "不外发的需求"),
    )
    doc = document(
        "".join(
            f'<a data-qidian-event="geo_article_card_click" href="/guide/{n}"><span class="feed-heading">{title}</span></a>'
            for n, title in enumerate(
                ["无线蓝牙耳机音质与佩戴", "半入耳式耳机音量音质", "入耳式蓝牙耳机音质"]
            )
        )
    )
    assert jd.guide_links(t, doc, URL)[0].endswith("/2")
    assert t.keywords(JD_GUIDE) == t.query
