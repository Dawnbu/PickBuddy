"""One query per requested role. No database, Tavily, model or file output."""

import argparse
import asyncio
import json
import sys

from buddy.agent import config
from buddy.agent.harness.guard import Gate, Policy
from buddy.shopping.sources import TOOLS, Access, ToolManager
from buddy.shopping.sources.extract import BLOCKED, article, document, product, text
from buddy.shopping.sources.planning import MALLS, SOCIAL, detail_url, plan


async def collect(query, sites, *, zhihu_api=False, market_api=False):
    tasks = plan(query, sites)
    if not tasks:
        return {"status": "请给出品类、型号及相符的平台", "sources": []}
    gates = {name: Gate(Policy()) for name in TOOLS}
    manager = ToolManager(
        config.defaults(),
        gates,
        lambda: None,
        lambda _: None,
        False,
        access=Access(zhihu_api=zhihu_api, market_api=market_api),
    )
    async with asyncio.timeout(30):
        results = await asyncio.gather(*(manager.run(task) for task in tasks))
    return {
        "coverage": {
            k: v for k, v in manager.coverage.items() if not k.startswith("Tavily")
        },
        "sources": [item for rows in results for item in rows],
    }


def supplied_page(query, sites, url, raw):
    """Parse user-supplied HTML in memory without executing embedded scripts."""
    if len(raw) > 2 * 1024 * 1024:
        return {"status": "页面超过 2 MiB", "sources": []}
    tasks = plan(query + " " + url, sites)
    if (
        len(tasks) != 1
        or len(tasks[0].sites) != 1
        or tasks[0].sites[0] not in MALLS + SOCIAL
    ):
        return {"status": "请提供支持的单一商品、笔记或回答地址", "sources": []}
    task = tasks[0]
    name = task.sites[0]
    if not task.direct or detail_url(url, name) != task.direct:
        return {"status": "地址与目标不匹配", "sources": []}
    html = document(raw)
    if BLOCKED.search(text(html)[:400]) or html.select_one("input[type=password]"):
        return {"coverage": {name: "需验证的页面"}, "sources": []}
    parser = product if name in MALLS else article
    rows = parser(task, name, html, task.direct)
    for row in rows:
        row["kind"] = "提供的页面 · " + row["kind"]
    return {
        "coverage": {name: "本地输入，未联网核实" if rows else "页面未命中"},
        "sources": rows,
    }


def main():
    parser = argparse.ArgumentParser(
        description="PickBuddy 单次原站查询，不使用模型或 Tavily"
    )
    parser.add_argument("query", help="例如 iPhone 16 512GB 参考价")
    parser.add_argument(
        "--site", action="append", choices=MALLS + SOCIAL, help="可重复选择平台"
    )
    parser.add_argument(
        "--zhihu-api", action="store_true", help="同时使用已配置的知乎官方搜索额度"
    )
    parser.add_argument(
        "--market-api",
        action="store_true",
        help="网页无结果时允许使用已配置的淘宝联盟、拼多多开放平台额度",
    )
    parser.add_argument(
        "--page-url", help="仅解析标准输入中有权提供的 HTML，指定其详情地址，全程离线"
    )
    args = parser.parse_args()
    if not 1 <= len(args.query) <= 1000:
        parser.error("查询长度应为 1 到 1000 字符")
    if args.page_url:
        if args.zhihu_api or args.market_api:
            parser.error("离线输入不能同时启用联网接口")
        result = supplied_page(
            args.query,
            args.site or [],
            args.page_url,
            sys.stdin.buffer.read(2 * 1024 * 1024 + 1),
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["sources"] else 2
    try:
        result = asyncio.run(
            collect(
                args.query,
                args.site or [],
                zhihu_api=args.zhihu_api,
                market_api=args.market_api,
            )
        )
    except TimeoutError:
        result = {"status": "查询超时", "sources": []}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["sources"] else 2


if __name__ == "__main__":
    sys.exit(main())
