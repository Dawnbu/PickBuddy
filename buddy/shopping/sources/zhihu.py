"""Optional first-party content search. Requires a Zhihu developer credential."""

import os
import re
import time

import httpx

from buddy.agent.harness.guard import Gate, Policy, ToolFault

from .extract import UNSAFE, document, fact, matches, relevant, text
from .fetch import Stop
from .planning import safe_url

ENDPOINT = "https://developer.zhihu.com/api/v1/content/zhihu_search"
GATE = Gate(Policy(concurrent=1, rate=1, timeout=5))


def evidence(task, items):
    for item in items[:3]:
        if not isinstance(item, dict) or item.get("ContentType") not in (
            "Article",
            "Answer",
        ):
            continue
        url = safe_url(item.get("Url") or "", "知乎", indexed=True)
        if not re.fullmatch(
            r"https://(?:www\.zhihu\.com/question/\d+/answer/\d+|zhuanlan\.zhihu\.com/p/\d+)",
            url,
        ):
            continue
        title = text(document(item.get("Title") or ""))[:120]
        body = text(document(item.get("ContentText") or ""))
        if (
            not title
            or UNSAFE.search(title)
            or not matches(task, title + " " + body[:100])
        ):
            continue
        if re.search("付费解锁|登录后查看|转载|广告推广|商业合作|赠品试用", body):
            continue
        for part in re.split(r"(?<=[。！？])", body):
            if 8 <= len(part) <= 240 and relevant(task, part):
                return [fact("知乎", url, title, part, "知乎开放平台内容节选")]
    return []


async def lookup(task, begin):
    async def query():
        async with httpx.AsyncClient(timeout=4, trust_env=False) as client:
            res = await client.get(
                ENDPOINT,
                params={"Query": task.keywords(), "Count": 3},
                headers={
                    "Authorization": "Bearer " + os.environ["ZHIHU_ACCESS_SECRET"],
                    "X-Request-Timestamp": str(int(time.time())),
                    "Content-Type": "application/json",
                },
            )
            res.raise_for_status()
            data = res.json()
        if data.get("Code") != 0:
            return None
        return evidence(task, data["Data"]["Items"])

    try:
        rows, _ = await GATE.execute(query, begin)
    except ToolFault as exc:
        raise Stop("知乎接口拒绝或暂不可用") from exc
    if rows is None:
        raise Stop("知乎接口未授权或额度不足")
    return rows
