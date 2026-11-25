"""Contract tests with synthetic, reordered and malformed provider data."""

from dataclasses import replace
from unittest.mock import AsyncMock

import httpx
import pytest

from buddy.agent.harness.guard import Gate, Policy
from buddy.shopping.sources import Access, ToolManager, connections, jd_union, web
from buddy.shopping.sources.extract import unique
from buddy.shopping.sources.fetch import Stop
from buddy.shopping.sources.justoneapi import client, jd, xhs
from buddy.shopping.sources.planning import PRODUCT, RESEARCH, Task

JD = Task(
    PRODUCT,
    ("京东",),
    "耳机",
    ("耳机",),
    budget=10000,
    query="无线蓝牙耳机 入耳式",
    ranking_terms=("入耳式",),
)
XHS = Task(
    RESEARCH, ("小红书",), "耳机", ("耳机",), query="无线耳机 音质", topics=("音质",)
)
SKU = "1000000011"
KEY = "ab" * 12
ITEM = {
    "id": SKU,
    "title": "蓝牙耳机 A 入耳式",
    "price": "89.99",
    "shopName": "测试店",
    "landUrl": f"https://item.jd.com/{SKU}.html",
}
TOKEN = "fixture-secret-123"


@pytest.fixture(autouse=True)
def setup(monkeypatch):
    monkeypatch.setenv("SHOPPING_SOURCE_OWNER", "owner")
    monkeypatch.setenv("JUSTONEAPI_TOKEN", TOKEN)
    monkeypatch.setattr(client, "GATE", Gate(Policy()))
    monkeypatch.setattr(connections, "active", set())
    monkeypatch.setattr(jd_union, "available", lambda _: False)


def session(owner="owner", limit=8):
    policies = {t: {"timeout": 26} for t in ("search_products", "search_reviews")}
    return ToolManager(
        {"roles": {}, "limits": {"tools": limit}, "tool_policies": policies},
        {},
        lambda: None,
        lambda _: None,
        False,
        access=Access(owner),
    )


def fake(monkeypatch, *replies):
    calls = []

    async def respond(self, req):
        assert req.url.host == "api.justoneapi.com"
        assert req.url.params["token"] == TOKEN
        calls.append(
            (req.url.path, {k: v for k, v in req.url.params.items() if k != "token"})
        )
        return httpx.Response(200, json=replies[len(calls) - 1])

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", respond)
    return calls


async def test_jd_search_only_budget_and_isolation(monkeypatch, caplog):
    second = dict(
        ITEM,
        id="1000000022",
        title="蓝牙耳机 B 半入耳式",
        price="100.01",
        landUrl="https://item.jd.com/1000000022.html",
    )
    items = [
        second,
        ITEM,
        ITEM,
        dict(ITEM, id="1000000033"),
        dict(ITEM, title="蓝牙耳机保护套"),
    ]
    calls = fake(monkeypatch, {"code": 0, "data": {"products": items}})
    s = session()
    with caplog.at_level("INFO"):
        (row,) = await s.site(JD, "京东")
    assert calls == [
        ("/api/jd/search-item-list/v1", {"keyword": JD.query, "page": "1"}),
    ]
    assert row["api_cents"] == 8999 and "搜索价" in s.coverage[jd.LABEL]
    assert row["url"] == ITEM["landUrl"] and "price_cents" not in row
    assert (
        s.state["tools"] == 1 and TOKEN not in str(row) + str(s.coverage) + caplog.text
    )
    assert len(list(unique([row, row]))) == 1


@pytest.mark.parametrize("price", [None, "", "暂无报价", "0", "100.01"])
async def test_no_extra_lookup_for_unusable_prices(monkeypatch, price):
    calls = fake(
        monkeypatch, {"code": 0, "data": {"products": [dict(ITEM, price=price)]}}
    )
    monkeypatch.setattr(web, "crawl", AsyncMock(return_value=[]))
    s = session()
    assert await s.site(JD, "京东") == []
    assert [path for path, _ in calls] == ["/api/jd/search-item-list/v1"]


async def test_direct_sku_without_price_never_triggers_another_api(monkeypatch):
    detail = {"num_iid": SKU, "title": ITEM["title"], "detail_url": ITEM["landUrl"]}
    calls = fake(monkeypatch, {"code": 0, "data": detail})
    monkeypatch.setattr(web, "crawl", AsyncMock(return_value=[]))
    assert await session().site(replace(JD, direct=ITEM["landUrl"]), "京东") == []
    assert calls == [("/api/jd/get-item-detail/v3", {"itemId": SKU})]


async def test_quota_errors_do_not_open_circuit_for_other_endpoints(monkeypatch):
    fake(monkeypatch, *[{"code": 601}] * 3, {"code": 0, "data": {"products": [ITEM]}})
    for _ in range(3):
        with pytest.raises(Stop, match="601"):
            await client.request("jd/get-item-detail/v3", lambda: None, itemId=SKU)
    (row,) = await session(limit=1).site(JD, "京东")
    assert row["api_cents"] == 8999


async def test_no_echoed_token_or_sensitive_errors(monkeypatch):
    fake(monkeypatch, {"code": 0, "data": {"products": [dict(ITEM, title=TOKEN)]}})
    monkeypatch.setattr(web, "crawl", AsyncMock(return_value=[]))
    s = session()
    assert await s.site(JD, "京东") == []
    assert TOKEN not in str(s.coverage)
    assert "敏感信息" in s.coverage[jd.LABEL]


async def test_direct_sku(monkeypatch):
    detail = {
        "num_iid": SKU,
        "title": ITEM["title"],
        "nick": "店铺",
        "price": "90.99",
        "detail_url": ITEM["landUrl"] + "#fragment",
        "props": [{"name": "颜色", "value": "黑色"}],
    }
    calls = fake(monkeypatch, {"code": 0, "data": detail})
    (row,) = await session().site(replace(JD, direct=ITEM["landUrl"]), "京东")
    assert row["api_cents"] == 9099 and "黑色" in row["excerpt"]
    assert calls == [("/api/jd/get-item-detail/v3", {"itemId": SKU})]
    assert not jd.candidate(JD, detail, sku="1000000022")


async def test_access_controls_and_fallback(monkeypatch):
    calls = fake(monkeypatch, {"code": 301, "message": "private"})
    primary = AsyncMock(return_value=[{"kind": "原页"}])
    monkeypatch.setattr(web, "crawl", primary)
    monkeypatch.setattr(connections, "read", primary)
    await session("other").site(JD, "京东")
    await session().site(replace(JD, live_only=True), "京东")
    monkeypatch.setattr(connections, "active", {"xhs"})
    await session().site(XHS, "小红书")
    assert not calls
    s = session()
    assert await s.site(JD, "京东") == [{"kind": "原页"}]
    assert "301" in s.coverage[jd.LABEL] and "private" not in str(s.coverage)
    monkeypatch.delenv("JUSTONEAPI_TOKEN")
    assert not session().access.justone


async def test_xhs_body_only(monkeypatch):
    note = {
        "id": KEY,
        "title": "无线耳机实测",
        "desc": "我使用这款耳机时感觉音质不错，但佩戴有点紧。",
        "time": 1720000000,
        "user": "private",
    }
    calls = fake(
        monkeypatch,
        {"code": 0, "data": {"items": [{"note": dict(note, desc="private")}]}},
        {
            "code": 0,
            "data": [{"note_list": [dict(note, id="bb" * 12, desc="private"), note]}],
        },
    )
    (row,) = await session().site(XHS, "小红书")
    assert row["published"].startswith("2024") and row["excerpt"] == note["desc"]
    assert "private" not in str(row) and row["url"].endswith(KEY)
    assert calls[1] == ("/api/xiaohongshu/get-note-detail/v1", {"noteId": KEY})


async def test_no_unverified_note(monkeypatch):
    fake(monkeypatch, {"code": 0, "data": []})
    with pytest.raises(Stop, match="未返回"):
        await xhs.lookup(
            replace(XHS, direct="https://www.xiaohongshu.com/explore/" + KEY),
            lambda: None,
            lambda: 1,
            lambda: 10,
            {},
        )
