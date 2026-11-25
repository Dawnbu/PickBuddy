"""Source selection lives here. Providers receive only the current lookup context."""

import asyncio
import os
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from . import connections, jd_union, marketplaces, web, zhihu
from .fetch import Reader, Stop
from .justoneapi import client as justone
from .justoneapi import jd as jd_api
from .justoneapi import xhs as xhs_api
from .planning import JD_GUIDE, Task


@dataclass(frozen=True)
class Access:
    owner: str | None = None
    market_api: bool = True
    zhihu_api: bool = True
    excluded: frozenset[str] = frozenset()

    @classmethod
    def for_request(cls, owner, text):
        excluded = {
            s.lower()
            for s in re.findall(
                r"(?:不要|禁止|不用|不允许|别)\s*(?:使用|用|调用)?\s*(第三方|JustOneAPI|Tavily)",
                text,
                re.IGNORECASE,
            )
        }
        return cls(owner, excluded=frozenset(excluded))

    @property
    def justone(self):
        return (
            self.market_api
            and not self.excluded.intersection({"第三方", "justoneapi"})
            and connections.bound(self.owner)
            and justone.configured()
        )

    @property
    def allow_fallback(self):
        return not self.excluded.intersection({"第三方", "tavily"})

    def authenticated(self, sites):
        return self.justone or any(
            connections.enabled(self.owner, name) for name in sites
        )


@dataclass(frozen=True)
class Lookup:
    task: Task
    site: str
    access: Access
    reader: Reader
    coverage: dict[str, str]
    remaining: Callable[[], int]
    charge: Callable[[], None]
    seconds: Callable[[], float]

    @property
    def connected(self):
        return connections.enabled(self.access.owner, self.site)


@dataclass(frozen=True)
class Channel:
    label: str
    available: Callable[[Lookup], bool]
    read: Callable[[Lookup], Awaitable[list[dict]]]
    needs_budget: bool = False
    once: bool = False


async def public(ctx):
    rows = await web.crawl(ctx.reader, ctx.task, ctx.site)
    ctx.coverage[ctx.site] = "原页已核实" if rows else "无匹配证据"
    if rows and ctx.site == JD_GUIDE:
        ctx.coverage[ctx.site] = "已核对型号和指南参考价，非实时售价"
    return rows


async def connected(ctx):
    return await connections.read(ctx.access.owner, ctx.reader, ctx.task, ctx.site)


def provider(adapter):
    async def read(ctx):
        return await adapter.lookup(
            ctx.task, ctx.charge, ctx.remaining, ctx.seconds, ctx.coverage
        )

    return Channel(
        adapter.LABEL,
        lambda c: c.access.justone and not c.task.live_only,
        read,
        needs_budget=True,
    )


async def union(ctx):
    return await jd_union.lookup(ctx.task, ctx.remaining, ctx.charge, ctx.coverage)


async def marketplace(ctx):
    if not marketplaces.configured(ctx.site):
        raise Stop("未配置凭据")
    rows = await marketplaces.lookup(ctx.task, ctx.site, lambda _: ctx.charge())
    ctx.coverage[marketplaces.SERVICES[ctx.site]] = (
        "仅商品线索，未核实规格报价" if rows else "无匹配商品"
    )
    return rows


async def zhihu_api(ctx):
    if not os.getenv("ZHIHU_ACCESS_SECRET"):
        raise Stop("未配置凭据")
    rows = await zhihu.lookup(ctx.task, lambda _: ctx.charge())
    ctx.coverage["知乎开放平台"] = "已匹配内容节选" if rows else "无匹配证据"
    return rows


# An empty label uses the platform name. Browser and public reads are mutually
# exclusive. A failed authenticated read never triggers another anonymous scrape.
PUBLIC = Channel("", lambda c: not c.connected, public)
ROUTES = {
    "京东": (
        provider(jd_api),
        Channel("京东浏览器", lambda c: c.connected, connected),
        PUBLIC,
        Channel(
            jd_union.LABEL,
            lambda c: (
                c.access.market_api
                and connections.bound(c.access.owner)
                and jd_union.available(c.task)
            ),
            union,
            needs_budget=True,
            once=True,
        ),
    ),
    "小红书": (
        Channel("小红书 MCP", lambda c: c.connected, connected),
        provider(xhs_api),
        PUBLIC,
    ),
    "知乎": (
        PUBLIC,
        Channel(
            "知乎开放平台",
            lambda c: c.access.zhihu_api and not c.task.direct,
            zhihu_api,
            needs_budget=True,
            once=True,
        ),
    ),
    **{
        name: (
            PUBLIC,
            Channel(
                label,
                lambda c: (
                    c.access.market_api and not c.task.direct and not c.task.live_only
                ),
                marketplace,
                needs_budget=True,
                once=True,
            ),
        )
        for name, label in marketplaces.SERVICES.items()
    },
}


async def resolve(ctx, attempted, progress):
    for channel in ROUTES.get(ctx.site, (PUBLIC,)):
        label = channel.label or ctx.site
        if not channel.available(ctx) or (channel.once and label in attempted):
            continue
        if channel.needs_budget and ctx.remaining() <= 0:
            ctx.coverage[label] = "工具预算不足"
            continue
        if channel.once:
            attempted.add(label)
        progress("正在核对" + label)
        try:
            rows = await channel.read(ctx)
        except TimeoutError:
            ctx.coverage[label] = "查询超时"
            continue
        except Stop as exc:
            ctx.coverage[label] = str(exc)
            if str(exc) in {"页面预算不足", "站点熔断", "站点繁忙"}:
                break
            continue
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
            ctx.coverage[label] = (
                "页面解析失败" if channel is PUBLIC else "响应格式异常"
            )
            continue
        except asyncio.CancelledError:
            if label != ctx.site:
                ctx.coverage[label] = "查询超时或已取消"
            raise
        if rows:
            ctx.coverage.setdefault(label, rows[0].get("kind", "已获取资料"))
            if label != ctx.site:
                ctx.coverage[ctx.site] = "已通过" + label.split(" · ")[0] + "获取"
            return rows
        ctx.coverage.setdefault(label, "无匹配证据")
    ctx.coverage.setdefault(ctx.site, "无匹配证据")
    return []
