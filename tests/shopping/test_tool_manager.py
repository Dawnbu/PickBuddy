"""Tool permissions and provider routing without real account or network access."""

from dataclasses import replace

import pytest

from buddy.agent import config
from buddy.agent.harness.guard import Gate, Policy
from buddy.shopping.sources import TOOLS, Access, Task, ToolManager, channels
from buddy.shopping.sources.extract import fact
from buddy.shopping.sources.fetch import Stop
from buddy.shopping.sources.planning import PRODUCT, RESEARCH

JD = Task(PRODUCT, ("京东",), "耳机", ("耳机",), live_only=True)


@pytest.fixture
def manager():
    return ToolManager(
        config.defaults(),
        {tool: Gate(Policy()) for tool in TOOLS},
        lambda: None,
        lambda _: None,
        False,
    )


@pytest.mark.parametrize(
    "tool,task",
    [
        ("raw_http", JD),
        ("search_reviews", JD),
        ("search_products", replace(JD, role=RESEARCH)),
        ("search_reviews", replace(JD, role=RESEARCH)),
        ("search_products", replace(JD, sites=("小红书",))),
        ("search_products", replace(JD, direct="https://example.com/item")),
    ],
)
async def test_invalid_tool_scope_never_reaches_a_channel(manager, tool, task):
    with pytest.raises(PermissionError):
        await manager.invoke(tool, task)
    assert not manager.coverage and not manager.visited and not manager.state["tools"]


async def test_new_channel_only_needs_registration(manager, monkeypatch):
    calls = []
    row = fact("京东", "https://item.jd.com/123456.html", "耳机", "型号 A", "商品")

    async def fail(ctx):
        calls.append("fail")
        raise Stop("站点响应异常")

    async def slow(ctx):
        calls.append("slow")
        raise TimeoutError

    async def read(ctx):
        calls.append(ctx.site)
        return [row, row]

    monkeypatch.setitem(
        channels.ROUTES,
        "京东",
        (
            channels.Channel("未连接", lambda c: False, fail),
            channels.Channel("主渠道", lambda c: True, fail),
            channels.Channel("慢渠道", lambda c: True, slow),
            channels.Channel("新渠道", lambda c: True, read),
            channels.Channel("备用", lambda c: True, fail),
        ),
    )
    assert await manager.run(JD) == [row]
    assert await manager.run(JD) == []
    assert calls == ["fail", "slow", "京东"]
    assert manager.coverage["慢渠道"] == "查询超时"
    assert manager.coverage["主渠道"] == "站点响应异常"
    assert manager.coverage["京东"] == "已通过新渠道获取"
    assert manager.state["tools"] == 1


def test_access_is_scoped_to_request_and_bound_account(monkeypatch):
    monkeypatch.setenv("SHOPPING_SOURCE_OWNER", "owner")
    monkeypatch.setenv("JUSTONEAPI_TOKEN", "fixture")
    assert not Access.for_request("other", "查耳机").justone
    limited = Access.for_request("owner", "不要调用第三方")
    assert not limited.justone and not limited.allow_fallback
    standard = Access.for_request("owner", "查耳机")
    assert standard.justone and standard.allow_fallback
