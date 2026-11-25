"""Optional, read-only product search through the platforms' own affiliate APIs."""

import hashlib
import os
import re
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx

from buddy.agent.harness.guard import Gate, Policy, ToolFault

from .extract import ACCESSORY, UNSAFE, document, fact, matches, text
from .fetch import Stop
from .planning import detail_url

SERVICES = {"淘宝": "淘宝联盟", "拼多多": "多多进宝"}
KEYS = {
    "淘宝": (
        "TAOBAO_APP_KEY",
        "TAOBAO_APP_SECRET",
        "TAOBAO_SESSION",
        "TAOBAO_ADZONE_ID",
    ),
    "拼多多": ("PDD_CLIENT_ID", "PDD_CLIENT_SECRET", "PDD_PID"),
}
GATES = {name: Gate(Policy(concurrent=1, rate=1, timeout=5)) for name in SERVICES}


def configured(name):
    return all(os.getenv(key, "").strip() for key in KEYS[name])


def request_for(task, name):
    credentials = [os.environ[key].strip() for key in KEYS[name]]
    if name == "淘宝":
        key, secret, session, adzone = credentials
        endpoint = "https://eco.taobao.com/router/rest"
        now = datetime.now(timezone(timedelta(hours=8)))
        fields = {
            "app_key": key,
            "session": session,
            "method": "taobao.tbk.dg.material.optional.upgrade",
            "format": "json",
            "v": "2.0",
            "timestamp": now.strftime("%Y-%m-%d %H:%M:%S"),
            "sign_method": "md5",
            "adzone_id": adzone,
            "q": task.keywords(),
            "page_no": "1",
            "page_size": "5",
        }
    else:
        client_id, secret, pid = credentials
        endpoint = "https://gw-api.pinduoduo.com/api/router"
        fields = {
            "client_id": client_id,
            "type": "pdd.ddk.goods.search",
            "timestamp": str(int(time.time())),
            "data_type": "JSON",
            "pid": pid,
            "keyword": task.keywords(),
            "page": "1",
            "page_size": "10",
        }
    # Both gateways specify the same signature over the sorted form fields.
    payload = secret + "".join(k + fields[k] for k in sorted(fields)) + secret
    fields["sign"] = hashlib.md5(payload.encode()).hexdigest().upper()
    return endpoint, fields


def parse_offer(task, name, item):
    if name == "淘宝":
        info = item.get("item_basic_info") or {}
        title, shop = info.get("title"), info.get("shop_title")
        # A promotion link or opaque material id cannot be treated as a numeric SKU.
        raw = str(info.get("item_url") or item.get("item_url") or "")
        link = detail_url("https:" + raw if raw.startswith("//") else raw, name)
        number = str(item.get("num_iid") or item.get("item_id") or "")
        if not link and number.isdecimal():
            link = detail_url(f"https://item.taobao.com/item.htm?id={number}", name)
        display = (item.get("price_promotion_info") or {}).get("zk_final_price")
        if not re.fullmatch(r"\d{1,7}(?:\.\d{1,2})?", str(display)):
            return None
        prices = {"活动展示价": int(Decimal(str(display)) * 100)}
    else:
        title, shop = item.get("goods_name"), item.get("mall_name")
        number = str(item.get("goods_id") or "")
        link = (
            detail_url(
                f"https://mobile.yangkeduo.com/goods.html?goods_id={number}", name
            )
            if number.isdecimal()
            else ""
        )
        prices = {
            label: int(str(item[k]))
            for k, label in [
                ("min_normal_price", "单买起价"),
                ("min_group_price", "拼单起价"),
            ]
            if re.fullmatch(r"[1-9]\d{0,8}", str(item.get(k)))
        }
    if not isinstance(title, str) or not isinstance(shop, str) or not shop.strip():
        return None
    title = text(document(title))
    if (
        not title
        or len(title) > 115
        or len(shop) > 45
        or not matches(task, title)
        or ACCESSORY.search(title)
        or UNSAFE.search(title + shop)
    ):
        return None
    if (
        not prices
        or min(prices.values()) <= 0
        or (task.budget and min(prices.values()) > task.budget)
    ):
        return None
    # No tracking redirect, click token, coupon link or promotional PID reaches the model.
    price_line = "、".join(
        f"{label} ¥{cents / 100:.2f}" for label, cents in prices.items()
    )
    excerpt = f"{title} · {shop} · {price_line}，具体规格及结算条件未核实"
    if len(excerpt) > 240:
        return None
    return fact(
        name,
        link or task.entry(name),
        title,
        excerpt,
        SERVICES[name] + "商品线索",
        reference_prices_cents=prices,
        seller=shop,
        link_type="商品页" if link else "平台搜索",
    )


def parse_results(task, name, payload):
    if not isinstance(payload, dict) or payload.get("error_response"):
        raise Stop("官方接口未授权或请求被拒绝")
    if name == "淘宝":
        data = payload["tbk_dg_material_optional_upgrade_response"]
        records = (data.get("result_list") or {}).get("map_data", [])
    else:
        records = payload["goods_search_response"].get("goods_list", [])
    if not isinstance(records, list):
        raise Stop("官方接口数据格式异常")
    rows = []
    for item in records[:5]:
        if not isinstance(item, dict):
            continue
        try:
            row = parse_offer(task, name, item)
        except (ValueError, TypeError, AttributeError):
            continue
        if row:
            rows.append(row)
    return rows[:3]


async def lookup(task, name, begin):
    async def query():
        endpoint, fields = request_for(task, name)
        async with httpx.AsyncClient(timeout=4, trust_env=False) as client:
            response = await client.post(endpoint, data=fields)
            response.raise_for_status()
            return response.json()

    try:
        data, _ = await GATES[name].execute(query, begin)
        return parse_results(task, name, data)
    except ToolFault as exc:
        raise Stop("官方接口请求受限或暂不可用") from exc
    except (ValueError, KeyError, AttributeError, TypeError) as exc:
        raise Stop("官方接口数据格式异常") from exc
