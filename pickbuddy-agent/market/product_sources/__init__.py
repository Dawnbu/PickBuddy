"""Registered adapters only. Tool arguments never select network endpoints or secrets."""

import os
from dataclasses import dataclass

from fastapi import HTTPException

from buddy.shopping.sources.fetch import Stop

from .base import ProductSource
from .justone_jd import JustOneJD

REGISTRY: dict[str, ProductSource] = {"jd.justoneapi": JustOneJD()}


@dataclass(frozen=True)
class Route:
    source: ProductSource
    limit: int


def settings(c):
    rows = {x["id"]: x for x in c.execute("SELECT * FROM tool_source").fetchall()}
    return [
        {
            "id": key,
            "platform": s.platform,
            "label": s.label,
            "provider": s.provider,
            "credential": s.credential,
            "configured": bool(os.getenv(s.credential, "").strip()),
            "endpoints": s.endpoints,
            "enabled": rows.get(key, {}).get("enabled", key == "jd.justoneapi"),
            "limit": rows.get(key, {}).get("max_results", 3),
        }
        for key, s in REGISTRY.items()
    ]


def update(c, cmd):
    key, enabled, limit = cmd.get("id"), cmd.get("enabled"), cmd.get("limit")
    if (
        set(cmd) - {"id", "action", "enabled", "limit"}
        or not isinstance(key, str)
        or key not in REGISTRY
        or type(enabled) is not bool
        or type(limit) is not int
        or not 1 <= limit <= 10
    ):
        raise HTTPException(422, "请检查数据源、开关和候选数量")
    if enabled:
        for other, src in REGISTRY.items():
            if other != key and src.platform == REGISTRY[key].platform:
                c.execute(
                    """INSERT INTO tool_source(id,enabled,max_results) VALUES(%s,false,3)
                    ON CONFLICT(id) DO UPDATE SET enabled=false""",
                    (other,),
                )
    c.execute(
        """INSERT INTO tool_source(id,enabled,max_results) VALUES(%s,%s,%s)
        ON CONFLICT(id) DO UPDATE SET enabled=excluded.enabled,max_results=excluded.max_results""",
        (key, enabled, limit),
    )


def routes(c):
    return [Route(REGISTRY[x["id"]], x["limit"]) for x in settings(c) if x["enabled"]]


async def lookup(sources, question, keyword):
    if not sources:
        raise Stop("商品数据源已关闭")
    direct = [(r, sku) for r in sources if (sku := r.source.identify(question))]
    if not direct and "://" in question:
        raise Stop("当前数据源不支持该商品链接")
    query = None if direct else keyword()
    for route, sku in direct or [(r, None) for r in sources]:
        source = route.source
        if not os.getenv(source.credential, "").strip():
            raise Stop("商品数据源未配置凭据")
        if sku:
            offer = await source.detail(sku)
            items = [offer] if offer else []
        else:
            items = await source.search(query)
        yield route, items
