"""External product offers and technical references for decision runs."""

import os
import re
import time
from urllib.parse import urlsplit

import httpx

from buddy.shopping.sources.extract import UNSAFE
from buddy.shopping.sources.fetch import Stop

from . import product_sources

TECH = re.compile(
    r"技术|官网说明|官方文档|专业知识|兼容|配置要求|系统要求|原理|标准|协议|规范|支持哪些|能否运行|内存够|怎么选.*参数"
)
REVIEWS = re.compile(
    "口碑|评价|测评|评测|体验|反馈|攻略|社区|使用感受|小红书|知乎|用户评论"
)
SHOP = re.compile("价格|报价|多少钱|推荐|购买|比价|帮我选|预算|找一款|商品链接")
PRICE_ONLY = re.compile("只(?:查|看|问|要|关心)(?:商品)?(?:价格|报价|价钱|多少钱)|(?:不用|无需|不要)看(?:测评|评测|口碑|评价)")
SOCIAL = ("xiaohongshu.com", "zhihu.com", "xhslink.com")


def keyword(text):
    text = text.strip()[:100]
    if (
        not text
        or UNSAFE.search(text)
        or re.search(
            r"(?i)token|api.?key|sk-|密码|地址|身份证|小红书|知乎|://|@|(?<!\d)1[3-9]\d{9}(?!\d)",
            text,
        )
    ):
        raise ValueError("请只给出不含个人信息的商品或技术关键词")
    return text


async def products(m, query):
    picks = {}
    observed = time.time_ns() // 1_000_000
    # Prefer a requested model such as G304 over G304X before applying the result limit.
    codes = re.findall(r"(?i)(?<![a-z0-9])[a-z]+\d{2,}[a-z0-9]*", m.q)
    async for route, offers in product_sources.lookup(
        m.routes, m.q, lambda: keyword(query or m.cat)
    ):
        source = route.source
        chosen = 0
        if codes:
            exact = re.compile(
                r"(?<![a-z0-9])(?:" + "|".join(codes) + r")(?![a-z0-9])", re.IGNORECASE
            )
            offers = sorted(offers, key=lambda offer: not exact.search(offer.title))
        for offer in offers:
            key = source.platform + ":" + offer.sku
            ref = (
                m.snapshots[key]["id"]
                if key in m.snapshots
                else f"p{len(m.snapshots) + 1}"
            )
            p = {
                "id": ref,
                "platform": source.platform,
                "channel": source.label,
                "sku": offer.sku,
                "model": offer.title,
                "spec": offer.spec,
                "price": offer.cents,
                "shop_name": offer.seller,
                "observed": observed,
                "url": offer.url,
                "total": offer.cents,
                "discount": 0,
                "freight": 0,
                "brand": "",
                "description": offer.spec,
            }
            m.snapshots[key] = p
            if chosen >= route.limit or key in picks or (m.cap and offer.cents > m.cap):
                continue
            if any(x in offer.title for x in m.memory.avoid):
                continue
            if (
                m.memory.no_in_ear
                and "入耳" in offer.title
                and "非入耳" not in offer.title
            ):
                continue
            picks[key] = p
            chosen += 1
    return list(picks.values())


def web_enabled(c):
    row = c.execute(
        "SELECT enabled FROM tool_source WHERE id='web.technical'"
    ).fetchone()
    return bool(row and row["enabled"])


def technical(query):
    token = os.getenv("TAVILY_API_KEY")
    if not token:
        raise Stop("未配置专业资料搜索")
    res = httpx.post(
        "https://api.tavily.com/search",
        headers={"Authorization": "Bearer " + token},
        json={
            "query": keyword(query) + " 官方技术文档",
            "exclude_domains": list(SOCIAL),
            "max_results": 4,
            "include_answer": False,
            "include_raw_content": False,
        },
        timeout=6,
        trust_env=False,
    )
    res.raise_for_status()
    hits = []
    for row in res.json().get("results", []):
        url = row.get("url") or ""
        parsed = urlsplit(url)
        host = (parsed.hostname or "").rstrip(".")
        if (
            parsed.scheme != "https"
            or not host
            or parsed.username
            or any(host == site or host.endswith("." + site) for site in SOCIAL)
        ):
            continue
        title, body = (row.get("title") or "")[:120], (row.get("content") or "")[:300]
        if not title or not body or UNSAFE.search(title + body):
            continue
        hits.append(
            {
                "id": f"web-{len(hits) + 1}",
                "title": title,
                "excerpt": body,
                "url": url,
                "relation": "专业资料 · 搜索摘要，未核验原文",
            }
        )
    return hits


def observations(m):
    fields = (
        "platform",
        "channel",
        "sku",
        "url",
        "model",
        "spec",
        "shop_name",
        "observed",
        "price",
    )
    return [
        {**{k: p[k] for k in fields}, "studied": p["id"] in m.studied}
        for p in m.snapshots.values()
    ]
