"""JD catalogue prices are indicative, never verified checkout offers."""

import re
from decimal import Decimal

from ..extract import ACCESSORY, BLOCKED, MONEY, UNSAFE, fact, matches
from ..jd import title_match
from ..planning import detail_url
from .client import request

LABEL = "JustOneAPI · 京东"
SPEC_FIELDS = {
    "型号",
    "主机机型",
    "颜色",
    "防水等级",
    "充电接口",
    "佩戴方式",
    "蓝牙版本",
    "内存容量",
    "处理器型号",
}


def candidate(task, item, *, sku=""):
    detail = bool(sku)
    key = str(item.get("num_iid" if detail else "id", ""))
    title = item.get("title")
    shop = item.get("nick" if detail else "shopName") or ""
    raw = item.get("detail_url" if detail else "landUrl")
    if not re.fullmatch(r"[0-9]{6,16}", key) or (detail and key != sku):
        return
    url = f"https://item.jd.com/{key}.html"
    if not isinstance(raw, str) or detail_url(raw, "京东") != url:
        return
    if (
        not isinstance(title, str)
        or not title.strip()
        or not isinstance(shop, str)
        or UNSAFE.search(title + " " + shop)
        or BLOCKED.search(title)
        or ACCESSORY.search(title)
        or not matches(task, title)
        or ("入耳式" in task.terms and not title_match("入耳式", title))
    ):
        return
    price = MONEY.fullmatch("￥" + str(item.get("price", "")))
    cents = int(Decimal(price[1]) * 100) if price else 0
    if not cents or (task.budget and cents > task.budget):
        return
    specs = []
    if detail:
        for prop in item.get("props") or []:
            if isinstance(prop, dict) and prop.get("name") in SPEC_FIELDS:
                value = prop.get("value")
                if isinstance(value, str) and value and not UNSAFE.search(value):
                    specs.append(f"{prop['name']} {value[:24]}")
    return fact(
        "京东",
        url,
        title,
        " · ".join(specs)[:240] or title[:120],
        "JustOneAPI · 商品详情" if detail else "JustOneAPI · 商品搜索",
        sku=key,
        seller=shop[:50],
        api_cents=cents,
    )


def shortlist(task, items):
    rows = {}
    for item in items[:60]:
        if isinstance(item, dict) and (row := candidate(task, item)):
            rows.setdefault(row["sku"], row)

    def rank(row):
        title = row["title"]
        return (
            -sum(title_match(t, title) for t in task.ranking_terms),
            -sum(title_match(t, title) for t in task.query.split()),
        )

    return sorted(rows.values(), key=rank)[:3]


async def lookup(task, charge, _remaining, _seconds, coverage):
    if task.direct:
        sku = task.direct.rsplit("/", 1)[-1].removesuffix(".html")
        if not re.fullmatch(r"[0-9]{6,16}", sku):
            return []
        data = await request("jd/get-item-detail/v3", charge, itemId=sku)
        row = candidate(task, data, sku=sku) if isinstance(data, dict) else None
        rows = [row] if row else []
    else:
        data = await request(
            "jd/search-item-list/v1", charge, keyword=task.keywords("京东"), page=1
        )
        rows = shortlist(task, data["products"])
    label = "京东详情参考价" if task.direct else "京东搜索价"
    coverage[LABEL] = (
        f"{label} · {len(rows)} 款" if rows else "未找到符合要求且有有效价格的商品"
    )
    return rows
