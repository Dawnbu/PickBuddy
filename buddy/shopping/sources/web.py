"""Public site retrieval and restricted Tavily index queries."""

import os
import re
from dataclasses import replace

import httpx

from buddy.agent.harness.guard import Gate, Policy

from .extract import (
    UNSAFE,
    article,
    candidates,
    fact,
    matches,
    product,
    relevant,
)
from .fetch import Stop
from .jd import read_guide
from .planning import (
    INDEX,
    JD_GUIDE,
    MALLS,
    PRODUCT,
    SITES,
    detail_url,
    safe_url,
)

SEARCH = Gate(Policy(timeout=6))


async def tavily(task):
    # The caller reserves the role's single attempt before entering this function.
    domains = sorted(
        {h for name in task.sites for h in SITES[name].hosts + INDEX.get(name, ())}
    )
    async with httpx.AsyncClient(timeout=6, trust_env=False) as client:
        response = await client.post(
            "https://api.tavily.com/search",
            headers={"Authorization": "Bearer " + os.environ["TAVILY_API_KEY"]},
            json={
                "query": task.keywords(),
                "include_domains": domains,
                "search_depth": "basic",
                "max_results": 5,
                "include_answer": False,
                "include_raw_content": False,
            },
        )
        response.raise_for_status()
        payload = response.json()
    rows = []
    for hit in payload.get("results", [])[:5]:
        title = hit.get("title") or ""
        body = hit.get("content") or ""
        # Index snippets frequently mix useful sentences with Markdown links.
        body = re.sub(r"!\[[^]]*\]\([^)]*\)|https?://[^\s)]+", " ", body)
        body = " ".join(body.split())
        if not title or not body or UNSAFE.search(title):
            continue
        # A catalogue can have thousands of words. Give the model only a window
        # around the matched item rather than the page navigation.
        key = task.terms[0]
        pattern = r"\s*".join(re.escape(ch) for ch in key if not ch.isspace())
        match = re.search(pattern, body, re.IGNORECASE)
        if match:
            start = max(0, match.start() - 36)
            body = body[start:]
        if not matches(task, title + " " + body[:180], strict=False) or (
            task.role == PRODUCT
            and not match
            and not matches(task, title, strict=False)
        ):
            continue
        for site in task.sites:
            url = safe_url(hit.get("url", ""), site, indexed=True)
            if not url or (task.direct and url != task.direct):
                continue
            if not relevant(task, title + " " + body[:240]):
                continue
            rows.append(
                fact(
                    site,
                    url,
                    title,
                    body[:239] + ("…" if len(body) > 239 else ""),
                    "搜索摘要，未核验原页",
                )
            )
            break
    return rows


async def crawl(reader, task, name):
    if name == JD_GUIDE:
        return await read_guide(reader, task)
    if name in ("兰蔻", "雅诗兰黛") and len(task.terms) > 1:
        target = "小黑瓶" if name == "兰蔻" else "小棕瓶"
        if target in task.terms:
            task = replace(task, terms=(target,))
    if name == "Adobe" and "剪辑" in task.topics:
        task = replace(task, terms=("Premiere",))
    entry = task.entry(name)
    soup, url = await reader.page(task, name, entry)
    parse = product if name in MALLS else article
    if task.direct or "{}" not in SITES[name].path:
        if task.direct and detail_url(url, name) != task.direct:
            return []
        return parse(task, name, soup, url)
    urls = candidates(task, name, soup, url)
    for item in urls:
        if name in MALLS:
            if not reader.details:
                raise Stop("页面预算不足")
            reader.details -= 1
        detail, final = await reader.page(task, name, item)
        if detail_url(final, name) != item:
            return []
        return parse(task, name, detail, final)
    return []
