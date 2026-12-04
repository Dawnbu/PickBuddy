"""JD Union's limited digital channel. No general keyword or main-site SKU access."""

import hashlib
import json
import os
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx

from buddy.agent.harness.guard import Gate, Policy, ToolFault

from .extract import BLOCKED, UNSAFE, fact, matches
from .fetch import Stop

GATE = Gate(Policy(rate=6, concurrent=1, timeout=4))
LABEL = "京东联盟精选"
SPECS = {
    "颜色",
    "防水等级",
    "充电接口",
    "佩戴方式",
    "蓝牙版本",
    "续航时间",
    "屏幕尺寸",
    "内存容量",
    "处理器型号",
}


def available(task):
    return (
        not task.direct
        and not task.live_only
        and re.search("耳机|手机|笔记本|平板|相机", task.category)
        and os.getenv("JD_UNION_APP_KEY")
        and os.getenv("JD_UNION_SECRET_KEY")
    )


def form(method, req):
    secret = os.environ["JD_UNION_SECRET_KEY"]
    fields = {
        "app_key": os.environ["JD_UNION_APP_KEY"],
        "method": "jd.union.open.goods." + method + ".query",
        "timestamp": datetime.now(timezone(timedelta(hours=8))).strftime(
            "%Y-%m-%d %H:%M:%S"
        ),
        "format": "json",
        "v": "1.0",
        "sign_method": "md5",
        "360buy_param_json": json.dumps(
            {"goodsReq": req}, ensure_ascii=False, separators=(",", ":")
        ),
    }
    raw = secret + "".join(k + fields[k] for k in sorted(fields)) + secret
    fields["sign"] = hashlib.md5(raw.encode()).hexdigest().upper()
    return fields


async def query(method, req, charge):
    async def post():
        async with httpx.AsyncClient(timeout=4, trust_env=False) as client:
            r = await client.post(
                "https://api.jd.com/routerjson", data=form(method, req)
            )
            r.raise_for_status()
            return r.json()

    try:
        payload, _ = await GATE.execute(post, lambda _: charge())
        envelope = payload[f"jd_union_open_goods_{method}_query_responce"]
        result = json.loads(envelope["queryResult"])
        code = result["code"]
        if code != 200:
            raise Stop(
                "京东联盟权限不足" if code in (403, 440) else "京东联盟业务请求失败"
            )
        return result.get("data") or []
    except ToolFault:
        raise Stop("京东联盟暂不可用或请求受限") from None
    except (KeyError, TypeError, ValueError, AttributeError):
        raise Stop("京东联盟响应异常") from None


def candidate(task, item):
    title, key = item.get("skuName", ""), str(item.get("itemId", ""))
    if not re.fullmatch("[A-Za-z0-9_-]{12,128}", key):
        return
    link = "jingfen.jd.com/detail/" + key + ".html"
    if item.get("materialUrl", "").removeprefix("https://") != link:
        return
    if (
        not matches(task, title)
        or ("入耳式" in task.terms and re.search("半入耳|不入耳|非入耳", title))
        or UNSAFE.search(title)
        or BLOCKED.search(title)
        or re.search(
            "保护壳|耳机套|手机壳|保护套|贴膜|租赁|二手|定金|维修|配件|转接线|收纳包",
            title,
        )
    ):
        return
    price = str((item.get("priceInfo") or {}).get("price"))
    if not re.fullmatch(r"\d{1,7}(?:\.\d{1,2})?", price):
        return
    cents = int(Decimal(price) * 100)
    if not cents or (task.budget and cents > task.budget):
        return
    shop = (item.get("shopInfo") or {}).get("shopName") or ""
    if UNSAFE.search(shop):
        return
    return fact(
        "京东",
        "https://" + link,
        title,
        f"{title[:100]} · {shop[:32]} · 联盟参考价 ￥{cents / 100:.2f}，非实时售价",
        "京东联盟参考价",
        union_cents=cents,
    )


def enrich(rows, details):
    for item in details:
        row = rows.get(item.get("itemId"))
        if not row or item.get("skuName") != row["title"]:
            continue
        if item.get("skuStatus") in (0, "0"):
            rows.pop(item["itemId"])
            continue
        groups = json.loads(
            (item.get("baseBigFieldInfo") or {}).get("propGroups") or "[]"
        )
        for group in groups:
            for attr in group.get("atts", []):
                name, vals = attr.get("attName"), attr.get("vals")
                if (
                    name in SPECS
                    and vals
                    and isinstance(vals[0], str)
                    and not UNSAFE.search(vals[0])
                ):
                    field = f" · {name} {vals[0][:20]}"
                    if len(row["excerpt"] + field) <= 240:
                        row["excerpt"] += field


async def lookup(task, remaining, charge, coverage):
    rows = {}
    try:
        for page in (1, 2):
            if remaining() < 1 or len(rows) >= 3:
                break
            items = await query(
                "jingfen", {"eliteId": 24, "pageIndex": page, "pageSize": 50}, charge
            )
            for item in items:
                if row := candidate(task, item):
                    rows[item["itemId"]] = row
                    if len(rows) == 3:
                        break
            if len(items) < 50:
                break
        coverage[LABEL] = (
            "数码家电频道参考价，非全站搜索" if rows else "精选频道无匹配商品"
        )
        if rows and remaining() > 0:
            details = await query(
                "bigfield", {"sceneId": 1, "itemIds": list(rows)}, charge
            )
            enrich(rows, details)
    except Stop as exc:
        coverage[LABEL] = ("仅参考价 · " if rows else "") + str(exc)
    except (AttributeError, ValueError, KeyError, TypeError):
        coverage[LABEL] = "联盟返回字段异常"
    return list(rows.values())
