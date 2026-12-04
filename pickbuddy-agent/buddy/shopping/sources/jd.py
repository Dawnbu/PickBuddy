"""Read JD's public consumer guides. Editorial references are not live offers."""

import re
from dataclasses import replace
from decimal import Decimal
from urllib.parse import urljoin

from .extract import ACCESSORY, UNSAFE, fact, matches, text
from .fetch import Stop
from .planning import JD_GUIDE, VARIANT, detail_url, norm


def title_match(term, title):
    # A preference for a feature should not promote a partial or negated match.
    return bool(re.search(r"(?<![半非不无])" + re.escape(norm(term)), norm(title)))


def guide_links(task, soup, url):
    key = next((x for x in task.terms if not VARIANT.fullmatch(x)), task.category)
    links = []
    for link in soup.select('a[data-qidian-event="geo_article_card_click"][href]')[:5]:
        dest = detail_url(urljoin(url, link["href"]), JD_GUIDE)
        title = text(link.select_one(".feed-heading"))[:100]
        if dest and norm(key) in norm(title) and not ACCESSORY.search(title):
            # Keep JD relevance order for ties instead of choosing the shortest headline.
            features = sum(title_match(word, title) for word in task.ranking_terms)
            score = sum(title_match(word, title) for word in task.query.split())
            links.append((-features, "系列" in title, -score, dest))
    return [row[-1] for row in sorted(links, key=lambda row: row[:-1])]


def references(task, soup, url):
    updated = text(soup.select_one("article .article-dates"))
    if (
        not re.search(r"\d{4}年\d{1,2}月\d{1,2}日", updated)
        or len(updated) > 42
        or UNSAFE.search(updated)
    ):
        return []
    if re.search(r"已过期|已失效", text(soup.select_one("article"))[:180]):
        return []
    heading = text(soup.select_one("h1"))[:120]
    if UNSAFE.search(heading) or ACCESSORY.search(heading):
        return []
    # A guide identifies the category. A model, variant or capacity must match the row.
    terms = tuple(
        term
        for term in task.terms
        if term != task.category
        or re.search(r"[A-Za-z0-9]", term)
        or norm(term) not in norm(heading)
    )
    row_task = replace(task, terms=terms)
    results = []
    for table in soup.select("article table"):
        rows = table.select("tr")
        if not rows:
            continue
        headings = [text(c) for c in rows[0].select("th,td")]
        if "参考价" not in headings:
            continue
        model = next(
            (
                i
                for i, h in enumerate(headings)
                if h in {"型号", "产品", "机型", "商品名称", "商品", "产品型号"}
            ),
            None,
        )
        if model is None:
            continue
        for row in rows[1:]:
            fields = [text(c) for c in row.select("th,td")]
            if len(fields) != len(headings):
                continue
            title = fields[model]
            if (
                not title
                or len(title) > 120
                or (terms and not matches(row_task, title))
                or UNSAFE.search(title)
                or ACCESSORY.search(title)
                or re.search("准新|翻新|官换|展示机|样机|资源机|租用", text(row))
            ):
                continue
            # Check version suffixes before joining the model and capacity columns.
            if any(
                re.search(
                    re.escape(norm(t))
                    + r"(?:max|ultra|plus|pro|mini|e(?=\d|[^a-z]|$))",
                    norm(title),
                )
                for t in task.terms
                if re.search(r"\d", t) and not VARIANT.fullmatch(t)
            ):
                continue
            price = fields[headings.index("参考价")].replace(",", "")
            amount = re.fullmatch(r"[¥￥]\s*(\d{1,7}(?:\.\d{1,2})?)", price)
            if not amount:
                continue
            cents = int(Decimal(amount[1]) * 100)
            if not cents or (task.budget and cents > task.budget):
                continue
            skus = {
                dest
                for a in row.select("a[href]")
                if (dest := detail_url(a["href"], "京东"))
            }
            if len(skus) != 1:
                continue
            features = " · ".join(
                value[:90]
                for key, value in zip(headings, fields)
                if key
                in {
                    "核心特点",
                    "适合人群",
                    "主要特点",
                    "核心卖点",
                    "核心配置",
                    "适用场景",
                }
                and value
                and not UNSAFE.search(value)
            )
            context = " · ".join(x for x in (heading, title, features) if x)
            results.append(
                fact(
                    "京东",
                    url,
                    title,
                    f"{context} · 指南参考价 {price} · {updated}，非实时售价，库存未知",
                    "官方指南参考价",
                    reference_cents=cents,
                    product_url=skus.pop(),
                    published=updated,
                )
            )
            if len(results) >= 3:
                return results
    return results


async def read_guide(reader, task):
    entry = task.entry(JD_GUIDE)
    if task.direct:
        if not reader.details:
            raise Stop("页面预算不足")
        reader.details -= 1
        soup, url = await reader.page(task, JD_GUIDE, entry)
        return references(task, soup, url) if url == entry else []
    soup, url = await reader.page(task, JD_GUIDE, entry)
    links = guide_links(task, soup, url)
    for link in links[:2]:
        if not reader.details:
            raise Stop("页面预算不足")
        reader.details -= 1
        article, final = await reader.page(task, JD_GUIDE, link)
        if final == link and (rows := references(task, article, final)):
            return rows
    return []
