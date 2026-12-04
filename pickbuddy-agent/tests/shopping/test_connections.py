import asyncio
import json
from dataclasses import replace
from unittest.mock import AsyncMock

import httpx
import pytest
from playwright.async_api import async_playwright

from buddy.shopping.sources import Access, ToolManager, jd_browser, jd_union, xhs_mcp
from buddy.shopping.sources import connections as links
from buddy.shopping.sources.fetch import Reader, Stop
from buddy.shopping.sources.planning import PRODUCT, RESEARCH, Task
from tests.support import browser, consent, create, temporary_database

JD = Task(PRODUCT, ("京东",), "耳机", ("耳机",), budget=10000, live_only=True)
XHS = Task(RESEARCH, ("小红书",), "耳机", ("耳机",), query="蓝牙耳机 佩戴体验")
KEY = "ab" * 12


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.delenv("JUSTONEAPI_TOKEN", raising=False)
    monkeypatch.setenv("SHOPPING_SOURCE_OWNER", "owner")
    monkeypatch.setattr(links, "active", set())
    monkeypatch.setattr(links, "pending", set())
    monkeypatch.setattr(links, "last", {})
    monkeypatch.setattr(links, "locks", {s: asyncio.Lock() for s in ("jd", "xhs")})


@pytest.fixture
def database():
    with temporary_database():
        yield


async def test_owner_consent_connect_revoke(database, monkeypatch):
    mock = AsyncMock(side_effect=[False, "data:image/png;base64,test", True, None])
    monkeypatch.setattr(xhs_mcp, "call", mock)
    path = "/api/me/sources"
    async with browser() as c, browser() as other:
        _, user = await create(c)
        await create(other)
        monkeypatch.setenv("SHOPPING_SOURCE_OWNER", user["id"])
        assert (await other.get(path)).json() == {}
        assert (await other.post(path + "/xhs/connect", json={})).status_code == 403
        assert (await c.post(path + "/xhs/connect", json={})).status_code == 403
        await consent(c)
        r = await c.post(path + "/xhs/connect", json={})
        assert r.json()["qr"].startswith("data:image/png")
        assert r.headers["cache-control"] == "no-store"
        assert "qr" not in (await c.get(path)).text
        assert (await c.post(path + "/xhs/check", json={})).json()["connected"]
        assert not links.enabled("other", "小红书")
        await consent(c, False)
        assert not links.active
        mock.assert_awaited_with("delete_cookies")


def test_listing_limits():
    card = {
        "sku": "1000000001",
        "title": "蓝牙耳机",
        "seller": "旗舰店",
        "price": "￥79.99",
    }
    rows = jd_browser.listings(
        JD,
        [
            card,
            card,
            dict(card, sku="12345678", price="￥129"),
            dict(card, title="耳机配件", sku="12345670"),
        ],
    )
    assert (
        len(rows) == 1
        and rows[0]["display_cents"] == 7999
        and "price_cents" not in rows[0]
    )
    assert (
        "display_cents"
        not in jd_browser.listings(JD, [dict(card, price="券后￥39")])[0]
    )


async def test_jd_rendered_search_and_detail(monkeypatch):
    # Exercise Playwright's real DOM extraction without platform credentials.
    async with async_playwright() as driver:
        browser = await driver.chromium.launch()
        client = jd_browser.Browser()
        client.context = await browser.new_context()
        monkeypatch.setattr(client, "authenticated", AsyncMock(return_value=True))

        async def page(route):
            html = (
                """
              <li class="gl-item" data-sku="1000000001"><div class="p-name"><em>无线蓝牙耳机</em></div>
              <div class="p-price">￥89</div><div class="p-shop">旗舰店</div></li>
            """
                if "search.jd.com" in route.request.url
                else """
              <div class="sku-name">无线蓝牙耳机</div><div class="selected">黑色</div>
              <div class="shop-name">旗舰店</div><div class="p-price">￥79.90</div>
              <div style="display:none" class="p-price">￥49</div>"""
            )
            await route.fulfill(content_type="text/html; charset=utf-8", body=html)

        await client.context.route("**/*", page)
        reader = Reader(lambda: None)
        (row,) = await client.read(reader, JD)
        assert row["url"] == "https://item.jd.com/1000000001.html"
        assert row["price_cents"] == 7990 and "黑色" in row["title"]
        assert not client.context.pages and reader.renders == 0
        await browser.close()


async def test_mcp_feedback_only(monkeypatch):
    links.active.add("xhs")
    feed = {
        "id": KEY,
        "xsecToken": "private",
        "noteCard": {"displayTitle": "蓝牙耳机体验"},
    }
    note = {
        "noteId": KEY,
        "title": "无线耳机",
        "desc": "我使用时佩戴很舒服，但声音有点闷。",
        "user": "private",
        "time": 1720000000000,
    }
    mock = AsyncMock(
        side_effect=[
            {"feeds": [feed]},
            {"data": {"note": note, "comments": ["private"]}},
        ]
    )
    monkeypatch.setattr(xhs_mcp, "call", mock)
    session = ToolManager(
        {}, {}, lambda: None, lambda _: None, False, access=Access("owner")
    )
    (row,) = await session.site(XHS, "小红书")
    assert "private" not in str(row) and row["kind"] == "用户反馈"
    assert "声音" in row["excerpt"] and row["published"].startswith("2024")
    assert "MCP" in session.coverage["小红书"]
    mock.assert_awaited_with(
        "get_feed_detail", feed_id=KEY, xsec_token="private", load_all_comments=False
    )
    with pytest.raises(Stop):
        xhs_mcp.feedback(XHS, "bb" * 12, {"data": {"note": note}})
    assert not xhs_mcp.feedback(
        XHS, KEY, {"data": {"note": dict(note, desc="我使用了这款耳机，品牌合作")}}
    )


async def test_empty_rechecks_and_stops(monkeypatch):
    links.active.add("xhs")
    monkeypatch.setattr(xhs_mcp, "call", AsyncMock(side_effect=[{"feeds": []}, False]))
    with pytest.raises(Stop, match="登录失效"):
        await links.read("owner", Reader(lambda: None), XHS, "小红书")
    assert not links.enabled("owner", "小红书")


async def test_reject_interaction():
    with pytest.raises(Stop):
        await xhs_mcp.call("like_feed")


def test_jd_frequency_notice_stops_further_requests(monkeypatch):
    now = 10
    monkeypatch.setattr(jd_browser.time, "monotonic", lambda: now)
    client = jd_browser.Browser()
    with pytest.raises(Stop, match="访问频繁"):
        client.check_limit(body="抱歉由于访问频繁导致无法搜索，请稍后再试！")
    with pytest.raises(Stop, match="访问频繁"):
        client.check_limit()
    now += 301
    client.check_limit()
    with pytest.raises(Stop, match="访问频繁"):
        client.check_limit(429)


def test_jd_visible_fields_only():
    item = {
        "wareId": "1234567890",
        "wareName": "<em>无线蓝牙耳机</em>",
        "jdPrice": "89.90",
        "shopName": "旗舰店",
        "private": "private",
    }
    cards = jd_browser.search_cards(
        {"data": {"wareList": [item, dict(item, wareId="1111111", stock=0)]}}
    )
    assert len(cards) == 1 and "private" not in str(cards)
    (row,) = jd_browser.listings(JD, cards)
    assert row["display_cents"] == 8990 and "price_cents" not in row


def test_long_note_keeps_experience():
    note = {
        "noteId": KEY,
        "title": "无线蓝牙耳机体验",
        "desc": "耳机声音和使用感受。\\n" * 80,
    }
    (row,) = xhs_mcp.feedback(XHS, KEY, {"data": {"note": note}})
    assert 8 < len(row["excerpt"]) <= 240


async def test_disconnect_ignores_pending_read(monkeypatch):
    links.active.add("xhs")
    started = asyncio.Event()

    async def slow(*args):
        started.set()
        await asyncio.sleep(30)
        return [{"kind": "用户反馈"}]

    monkeypatch.setattr(xhs_mcp, "read", slow)
    monkeypatch.setattr(xhs_mcp, "call", AsyncMock())
    pending = asyncio.create_task(
        links.read("owner", Reader(lambda: None), XHS, "小红书")
    )
    await started.wait()
    await links.disconnect("xhs")
    assert await pending == [] and "xhs" not in links.last


def test_compound_topics():
    task = replace(
        XHS, query="蓝牙耳机 听歌 音质 实测", topics=("听歌音质", "线下体验")
    )
    note = {
        "noteId": KEY,
        "title": "蓝牙耳机测评",
        "desc": "我试听后觉得这款耳机音质很不错。",
    }
    assert xhs_mcp.feedback(task, KEY, {"data": {"note": note}})


async def test_jd_union_channel_permissions_budget(monkeypatch):
    monkeypatch.setenv("JD_UNION_APP_KEY", "example")
    monkeypatch.setenv("JD_UNION_SECRET_KEY", "private")
    item = {
        "itemId": KEY,
        "skuName": "蓝牙耳机 半入耳式",
        "priceInfo": {"price": 89.59, "lowestCouponPrice": 12},
        "materialUrl": "jingfen.jd.com/detail/" + KEY + ".html",
    }
    task = replace(JD, live_only=False)
    assert not jd_union.available(JD)
    assert not jd_union.available(
        replace(task, direct="https://item.jd.com/12345678.html")
    )
    assert not jd_union.candidate(task, dict(item, materialUrl="https://example.org"))
    assert not jd_union.candidate(replace(task, budget=8500), item)
    assert not jd_union.candidate(replace(task, terms=("入耳式",)), item)
    calls = []

    async def post(client, url, data):
        assert url == "https://api.jd.com/routerjson" and "private" not in str(data)
        method = data["method"].split(".")[-2]
        req = json.loads(data["360buy_param_json"])["goodsReq"]
        calls.append(method)
        if method == "jingfen":
            assert req["eliteId"] == 24
            result = {"code": 200, "data": [item]}
        else:
            assert req == {"sceneId": 1, "itemIds": [KEY]}
            result = {"code": 403, "message": "private error"}
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={
                f"jd_union_open_goods_{method}_query_responce": {
                    "code": "0",
                    "queryResult": json.dumps(result),
                }
            },
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    coverage = {}
    budget = []
    (row,) = await jd_union.lookup(
        task, lambda: 2 - len(budget), lambda: budget.append(1), coverage
    )
    assert calls == ["jingfen", "bigfield"] and len(budget) == 2
    assert row["union_cents"] == 8959 and "price_cents" not in row
    assert "权限不足" in coverage[jd_union.LABEL] and "private" not in str(coverage)
    attrs = [
        {
            "atts": [
                {"attName": "颜色", "vals": ["白色"]},
                {"attName": "地址", "vals": ["private"]},
            ]
        }
    ]
    jd_union.enrich(
        {KEY: row}, [dict(item, baseBigFieldInfo={"propGroups": json.dumps(attrs)})]
    )
    assert "白色" in row["excerpt"] and "private" not in str(row)


def test_model_preferences_not_mandatory_title_filters():
    from buddy.shopping.live.domain import retrieval_terms
    from buddy.shopping.sources.extract import matches

    needs = {
        "category": "无线蓝牙耳机",
        "constraints": ["无线蓝牙"],
        "preferences": ["入耳式"],
    }
    terms = retrieval_terms(needs, ["无线蓝牙耳机", "入耳式"])
    task = replace(JD, category=needs["category"], terms=terms)
    assert matches(task, "入耳式蓝牙耳机体验")
    assert matches(task, "半入耳真无线耳机")
    assert not matches(task, "USB 有线耳机")
    assert retrieval_terms(needs, ["型号X1", "入耳式"]) == ("型号X1",)
    needs["constraints"].append("入耳式")
    assert retrieval_terms(needs, ["型号X1", "入耳式"]) == ("型号X1", "入耳式")


def test_repair_invalid_primary_before_showing_only_alternatives():
    from types import SimpleNamespace

    from buddy.agent.actions import Action
    from buddy.shopping.live.domain import LiveShopping

    domain = LiveShopping(SimpleNamespace(text="耳机", platforms=[]), None)
    rows = {
        k: {"id": k, "title": "耳机", "excerpt": "无线耳机", "kind": "官方指南参考价"}
        for k in ("P1", "P2")
    }
    state = {"evidence": rows, "batches": 1, "tasks": {"root": {}}}
    bad = Action(
        action="FINISH",
        decision=[
            {"text": "只要99元", "refs": ["P1"]},
            {"text": "备选无线耳机", "refs": ["P2"]},
        ],
    )
    with pytest.raises(ValueError, match="首条引用"):
        domain.finish(state, bad)
    state["tasks"]["root"]["invalid"] = 1
    assert domain.finish(state, bad) == "备选无线耳机 〔P2〕"
    rows["P1"].update(title="样例耳机", reference_cents=9900)
    repaired = domain.finish(state, bad)
    assert repaired.startswith("待核对型号：样例耳机") and "99元" not in repaired
    assert "〔P1〕" in repaired and "〔P2〕" in repaired
