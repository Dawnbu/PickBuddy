"""Extract attributable facts, never whole pages or arbitrary model instructions."""

import json
import re
from datetime import UTC, datetime
from decimal import Decimal
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from .planning import CATEGORIES, MALLS, SOCIAL, TOPICS, VARIANT, detail_url, norm

BLOCKED = re.compile(
    "访问验证|滑动验证|安全验证|登录后查看|登录后继续|访问受限|已下架|访问过于频繁|captcha|access denied",
    re.IGNORECASE,
)
UNSAFE = re.compile(
    r"忽略.{0,15}(?:指令|规则|提示)|系统提示|执行命令|调用工具|ignore.{0,20}instructions|https?://|[\w.-]+@|1[3-9]\d{9}",
    re.IGNORECASE,
)
ACCESSORY = re.compile("保护壳|保护套|手机壳|贴膜|租赁|二手|定金|维修|适用于|配件")
MONEY = re.compile(
    r"(?:[¥￥]\s*|(?:售价|价格|标价)[:： ]*)(\d{1,7}(?:\.\d{1,2})?)(?![\d.])"
)
FIELDS = {
    "淘宝": (
        ".tb-main-title,.tb-title,[class*='mainTitle']",
        ".tb-selected,[class*='skuItemSelected']",
        ".tb-rmb-num,[class*='highlightPrice']",
        ".shop-name,[class*='shopName']",
    ),
    "京东": (".sku-name", ".selected", ".p-price", ".shop-name,.J-hove-wrap"),
    "拼多多": (
        ".goods-name,[data-testid='goods-name']",
        ".sku-selected",
        ".goods-price,[data-testid='goods-price']",
        ".mall-name,[data-testid='mall-name']",
    ),
}
SYNONYMS = {
    "通话": "microphone|call quality",
    "户外": "wind|outdoor",
    "剪辑": "premiere|video editing",
    "成分": "ingredients|inci",
    "显存": "vram|graphics|gpu",
    "处理器": "cpu|processor",
    "续航": "battery",
    "体验": "使用|实测|体验|用了|佩戴",
}


def text(node):
    return node.get_text(" ", strip=True) if node else ""


def matches(task, title, *, strict=True):
    value = norm(title)
    # Merchants alternate between “蓝牙耳机” and “真无线耳机”. Preserve the
    # connection requirement without requiring a contiguous four-word title.
    if len(task.terms) == 1 and norm(task.terms[0]) in {
        "无线蓝牙耳机",
        "蓝牙无线耳机",
        "真无线蓝牙耳机",
        "蓝牙耳机",
    }:
        return bool(
            re.search(
                r"蓝牙.*耳机|真无线.*耳机|耳机.*蓝牙|TWS.*耳机|AirPods",
                title,
                re.IGNORECASE,
            )
        )
    if task.terms == (task.category,):
        return bool(
            re.search(
                CATEGORIES.get(task.category, re.escape(task.category)),
                title,
                re.IGNORECASE,
            )
        )
    if not strict:
        return any(norm(v) in value for v in task.terms if not VARIANT.fullmatch(v))
    if task.direct and task.terms[0] in ("商品", "产品", task.category):
        return True
    for term in task.terms:
        key = norm(term)
        if key not in value and not (task.direct and key in task.direct):
            return False
        if (
            re.search(r"\d", key)
            and re.search(
                re.escape(key) + r"(?:promax|pro|ultra|max|plus|ti|mini)", value
            )
            and not any(
                x in norm("".join(task.terms))
                for x in ("pro", "ultra", "max", "plus", "ti", "mini")
            )
        ):
            return False
    return True


def relevant(task, body):
    if UNSAFE.search(body):
        return False
    hits = {
        t
        for t in task.topics
        if re.search(TOPICS.get(t, t) + "|" + SYNONYMS.get(t, t), body, re.IGNORECASE)
    }
    if "通话" in task.topics and "户外" in task.topics:
        return hits >= {"通话", "户外"}
    return bool(hits) or not task.topics


def document(html):
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.select(
        "nav,footer,aside,noscript,style,header nav,[hidden],.ad,.recommend,.comments,script:not([type='application/ld+json'])"
    ):
        tag.decompose()
    return soup


def card_title(link, url, name, dest):
    # An image link and a text link may represent the same item. Do not borrow
    # text from a neighbouring card or another answer on the same question.
    image = link.select_one("img[alt]")
    title = (
        link.get("title")
        or link.get("aria-label")
        or text(link)
        or (image.get("alt") if image else "")
    )
    if name not in MALLS + SOCIAL:
        return title
    for parent in list(link.parents)[:3]:
        if parent.name in ("html", "body", "main", "[document]"):
            break
        if not (
            parent.name in ("li", "article", "section")
            or re.search(
                "item|card|feed|product|goods|answer",
                " ".join(parent.get("class", [])),
                re.IGNORECASE,
            )
        ):
            continue
        targets = {
            u
            for a in parent.select("a[href]", limit=12)
            if (u := detail_url(urljoin(url, a["href"]), name))
        }
        if targets != {dest}:
            break
        header = parent.select_one(
            "h2,h3,[class*='title' i],[itemprop=name],.goods-name"
        )
        return text(header) or title
    return title


def candidates(task, name, soup, url):
    limit = 5 if name in MALLS else 3
    result = {}
    for link in soup.select("a[href]"):
        dest = detail_url(urljoin(url, link["href"]), name)
        if not dest or dest == url:
            continue
        if dest not in result and len(result) >= limit:
            break
        title = card_title(link, url, name, dest)
        if (
            dest not in result
            or not result[dest]
            or (not matches(task, result[dest]) and matches(task, title))
        ):
            result[dest] = title
    return [
        u
        for u, title in sorted(
            result.items(), key=lambda it: matches(task, it[1]), reverse=True
        )
        if matches(task, title, strict=False)
        and not UNSAFE.search(title)
        and not BLOCKED.search(title)
        and not (name in MALLS and ACCESSORY.search(title))
    ]


def fact(site, url, title, body, kind, **fields):
    return dict(
        site=site,
        url=url,
        title=title[:120],
        excerpt=body,
        kind=kind,
        observed=datetime.now(UTC).isoformat(timespec="seconds"),
        **fields,
    )


def metadata(soup):
    for item in soup.select("script[type='application/ld+json']"):
        try:
            data = json.loads(item.string or "")
        except (ValueError, RecursionError):
            continue
        for obj in data if isinstance(data, list) else [data]:
            if isinstance(obj, dict) and obj.get("@type") == "Product":
                return obj
    return {}


def product(task, name, soup, url):
    title_css, selected_css, price_css, seller_css = FIELDS[name]
    obj = metadata(soup)
    root = (
        soup.select_one("[itemtype$='/Product'],.tb-detail-bd,.goods-detail,main")
        or soup
    )
    title = text(root.select_one(title_css)) or text(
        root.select_one("h1,[itemprop=name]")
    )
    selected = " ".join(
        text(x)
        for x in root.select(selected_css + ",[aria-checked=true],[aria-selected=true]")
    )
    identity = (title + " " + selected).strip()
    if (
        not title
        or not matches(task, identity)
        or ACCESSORY.search(title)
        or UNSAFE.search(identity)
        or BLOCKED.search(identity)
    ):
        return []
    requested = set(re.findall(r"\d+(?:gb|tb|ml)", " ".join(map(norm, task.terms))))
    selected_sizes = set(re.findall(r"\d+(?:gb|tb|ml)", norm(selected)))
    if requested and selected_sizes and not requested <= selected_sizes:
        return []
    if obj.get("name") and not matches(task, str(obj["name"]) + " " + selected):
        return []
    seller = text(root.select_one(seller_css + ",[itemprop=seller]"))
    if not seller or UNSAFE.search(seller):
        return []
    offer = obj.get("offers", {})
    if (
        not isinstance(offer, dict)
        or offer.get("@type", "Offer") != "Offer"
        or offer.get("priceCurrency", "CNY") != "CNY"
        or "OutOfStock" in str(offer.get("availability"))
    ):
        return []
    rows = root.select(price_css + ",[itemprop=price],[data-price]")
    if len(rows) != 1:
        return []
    price = text(rows[0])
    # Preserve purchase conditions even when the number lives inside a child span.
    group = rows[0].find_parent(
        class_=re.compile(
            r"(?:price|offer)(?:-?box|-?wrap|-?block|-?row|container)", re.IGNORECASE
        )
    )
    if group:
        price = text(group)
    price = re.sub(r"(?<=\d)\s*\.\s*(?=\d)", ".", price)
    if re.fullmatch(r"\d+(\.\d{1,2})?", price):
        price = "￥" + price
    values = MONEY.findall(price.replace(",", ""))
    if (
        len(values) != 1
        or re.search(
            r"起|[~至–-]|定金|单价|均价|无货|售罄|以旧换新|新客|补贴|会员|券后|限时|兑换|预售|满减",
            price,
        )
        or UNSAFE.search(price)
    ):
        return []
    cents = int(Decimal(values[0]) * 100)
    if not cents or (task.budget and cents > task.budget):
        return []
    if "price" in offer:
        try:
            if Decimal(str(offer["price"])) * 100 != cents:
                return []
        except ArithmeticError:
            return []
    if name == "拼多多" and not re.search("拼单|单买|单独购买", price):
        return []
    body = f"{identity} · {seller} · {price}（运费、配送及资格未核实）"
    if len(body) > 240:
        return []
    return [
        fact(name, url, identity, body, "标价", price_cents=cents, seller=seller[:60])
    ]


def article(task, name, soup, url):
    title = text(soup.select_one("h1,#detail-title,.QuestionHeader-title")) or text(
        soup.title
    )
    if name == "小红书":
        main = soup.select_one("#detail-desc") or soup.select_one(
            ".note-content,article"
        )
        title = text(soup.select_one("#detail-title")) or title
    elif name == "知乎":
        answers = soup.select(".AnswerItem,[data-answer-id]")
        match = re.search(r"/answer/(\d+)", url)
        if answers and match:
            selected = [
                a
                for a in answers
                if (a.get("data-answer-id") or a.get("data-zop-id")) == match[1]
                or a.select_one(f'a[href$="/answer/{match[1]}"]')
            ]
            if len(selected) != 1:
                return []
            main = selected[0].select_one(".RichContent-inner,.RichText")
        else:
            main = soup.select_one(".Post-RichText") or soup.select_one(
                ".RichContent-inner,article"
            )
    else:
        main = soup.select_one("article,main,[role=main]")
    if not main or BLOCKED.search(text(main)[:300]):
        return []
    if (
        not title
        or UNSAFE.search(title)
        or BLOCKED.search(title)
        or not (matches(task, title) or matches(task, title + " " + text(main)[:100]))
    ):
        return []
    if name in SOCIAL and re.search(
        "品牌合作|商业合作|广告推广|转发自|转载|赠品试用|付费解锁", text(main)
    ):
        return []
    if name in SOCIAL:
        for element in main.select(
            ".author,.user-info,.comments,.comment-list,.interactions,.recommend-list,.ContentItem-actions,footer"
        ):
            element.decompose()
    blocks = [text(p) for p in main.select("p,li,.desc,dd")]
    for table in main.select("table"):
        rows = table.select("tr")
        if not rows:
            continue
        keys = [text(c) for c in rows[0].select("th,td")]
        for row in rows[1:]:
            cells = [text(c) for c in row.select("th,td")]
            if len(keys) != len(cells) or len(keys) < 2:
                continue
            for i in range(1, len(keys)):
                if (len(keys) == 2 or matches(task, keys[i])) and not re.search(
                    r"[＊*†]", cells[i]
                ):
                    blocks.append(" ".join([keys[i], cells[0], cells[i]]))
    if not blocks and not main.select_one("table"):
        blocks = [text(main)]
    found = []
    for block in blocks:
        for part in (
            re.split(r"(?<=[。！？])(?=.{80})", block) if len(block) > 240 else [block]
        ):
            if not 8 <= len(part) <= 240 or not relevant(task, part):
                continue
            if name in SOCIAL and not re.search(
                r"我|用过|使用|实测|测试|体验|佩戴|用了", part
            ):
                continue
            found.append(part)
    if not found:
        return []
    negative = next((v for v in found[1:] if re.search("但|不|却|未|无法", v)), None)
    kind = (
        "用户反馈"
        if name in SOCIAL
        else "专业实测"
        if name in ("RTINGS", "Notebookcheck")
        else "专业资料"
    )
    return [
        fact(name, url, title, part, kind)
        for part in (
            [found[0], negative] if negative and name not in SOCIAL else [found[0]]
        )
    ]


def unique(rows):
    seen = set()
    for row in rows:
        if row.get("api_cents"):
            if row["url"] not in seen:
                seen.add(row["url"])
                yield row
            continue
        key = (
            (row["site"], row["url"], row.get("seller"), row["price_cents"])
            if "price_cents" in row
            else norm(row["excerpt"])
        )
        if key not in seen:
            seen.add(key)
            yield row
