"""One isolated, interactive JD login. Only read visible product fields."""

import re
import time
from contextlib import suppress
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import Error, TimeoutError, async_playwright

from .extract import ACCESSORY, BLOCKED, MONEY, UNSAFE, document, fact, matches, product
from .fetch import Stop
from .planning import detail_url

LOGIN = "https://passport.jd.com/new/login.aspx"
CARDS = "li.gl-item[data-sku],div[data-sku],[data-sku].gl-item"
FIELDS = """cards => cards.filter(c=>c.offsetWidth && c.offsetHeight).slice(0,24).map(c=>{
    const field = css => Array.from(c.querySelectorAll(css)).find(n=>n.offsetWidth && n.offsetHeight)?.innerText.trim() || '';
    return {sku:c.dataset.sku,title:field('.p-name em,.p-name,[class*=title],[class*=Title]'),
            price:field('.p-price,[class*=price],[class*=Price]'),
            seller:field('.p-shop,[class*=shopName],[class*=shop_name]')};
})"""


def is_search_result(response):
    u = urlsplit(response.url)
    return (
        u.scheme == "https"
        and u.hostname in {"api.m.jd.com", "search.jd.com", "api.jd.com"}
        and parse_qs(u.query).get("functionId") == ["pc_search_searchWare"]
        and response.status == 200
    )


def search_cards(payload):
    """Project only the fields displayed by the normal JD search. Never replay requests."""
    data = payload.get("data") or {}
    cards = []
    for item in (data.get("wareList") or [])[:24]:
        if item.get("stock") in (False, 0, "0") or item.get("deliveryable") in (
            False,
            0,
            "0",
        ):
            continue
        sku = str(
            item.get("skuId") or item.get("wareId") or item.get("productId") or ""
        )
        title = str(item.get("wareName") or item.get("shortName") or "")
        price = str(
            item.get("jdPrice")
            or item.get("jdPriceText")
            or item.get("realPrice")
            or ""
        )
        if re.fullmatch(r"\d+(?:\.\d{1,2})?", price):
            price = "￥" + price
        cards.append(
            {
                "sku": sku,
                "title": re.sub("<[^>]+>", "", title),
                "price": price,
                "seller": str(item.get("shopName") or ""),
            }
        )
    return cards


def listings(task, cards):
    results = {}
    for card in cards:
        sku, title, seller, price = (
            card[k] for k in ("sku", "title", "seller", "price")
        )
        if not re.fullmatch(r"\d{6,16}", sku) or sku in results or not title:
            continue
        if (
            not matches(task, title)
            or ACCESSORY.search(title)
            or UNSAFE.search(title + seller + price)
            or BLOCKED.search(title)
        ):
            continue
        url = f"https://item.jd.com/{sku}.html"
        price = re.sub(r"\s+", "", price).replace(",", "")
        amount = MONEY.fullmatch(price)
        cents = int(Decimal(amount[1]) * 100) if amount else 0
        if cents and task.budget and cents > task.budget:
            continue
        fields = {"seller": seller[:60]} if seller else {}
        label = "商品线索，未核实标价"
        if cents:
            fields["display_cents"] = cents
            label = "搜索页展示价"
        body = (
            f"{title[:120]} · {seller[:60]} · {label}"
            + (price if cents else "")
            + "（未核实到手价）"
        )
        results[sku] = fact("京东", url, title, body, label, **fields)
    return sorted(results.values(), key=lambda x: "display_cents" not in x)[:3]


class Browser:
    driver = context = login = None
    pause_until = 0.0

    def check_limit(self, status=200, body=""):
        if status == 429 or re.search(
            r"访问(?:过于|过)?频繁|内容太火爆|请求频繁", body
        ):
            self.pause_until = time.monotonic() + 300
        if time.monotonic() < self.pause_until:
            raise Stop("京东提示访问频繁，本机暂停读取，请稍后再试")

    async def close(self):
        if self.driver:
            with suppress(Error):
                await self.driver.stop()
        self.driver = self.context = self.login = None

    async def connect(self):
        await self.close()
        self.driver = await async_playwright().start()
        browser = await self.driver.chromium.launch(channel="msedge", headless=False)
        self.context = await browser.new_context(accept_downloads=False, locale="zh-CN")
        self.login = await self.context.new_page()
        await self.login.goto(LOGIN, wait_until="domcontentloaded", timeout=20000)

    async def authenticated(self):
        if not self.context or not self.context.browser.is_connected():
            return False
        names = {c["name"] for c in await self.context.cookies("https://www.jd.com/")}
        return {"pt_key", "pt_pin"} <= names or {"thor", "pin"} <= names

    async def open_page(self, reader, task, url, selector):
        reader.check()
        if not reader.renders:
            raise Stop("页面预算不足")
        reader.spend(task.role)
        reader.renders -= 1
        page = await self.context.new_page()
        search = urlsplit(url).hostname == "search.jd.com"
        replies = []
        if search:
            page.on(
                "response", lambda r: replies.append(r) if is_search_result(r) else None
            )
        try:
            response = await page.goto(url, wait_until="domcontentloaded", timeout=9000)
            if not response or response.status == 403:
                raise Stop("京东拒绝访问")
            self.check_limit(response.status)
            if urlsplit(page.url).hostname == urlsplit(url).hostname:
                with suppress(TimeoutError):
                    await page.locator(selector).first.wait_for(
                        timeout=5500 if search else 4000
                    )
            if "passport.jd.com" == urlsplit(page.url).hostname:
                raise Stop("登录失效，请重新连接")
            body = (await page.locator("body").inner_text(timeout=1500))[:1600]
            self.check_limit(body=body)
            if urlsplit(page.url).hostname != urlsplit(url).hostname or re.search(
                "安全验证|拖动滑块|完成验证|验证码验证",
                body,
            ):
                raise Stop("平台要求验证，已停止读取")
            if search:
                cards = await page.locator(CARDS).evaluate_all(FIELDS)
                if not cards:
                    cards = await page.locator('a[href*="item.jd.com/"]').evaluate_all(r"""links => links.slice(0,50).flatMap(a=>{
                        const sku = a.href.match(/^https:\/\/item\.jd\.com\/(\d+)\.html/)?.[1];
                        if(!sku || !a.offsetWidth) return [];
                        let c = a;
                        for(let i=0; c && i<5; i++, c=c.parentElement){
                            const lines=c.innerText.split('\n').map(x=>x.trim()).filter(Boolean);
                            if(lines.length>30 || [...c.querySelectorAll('a[href*="item.jd.com/"]')].some(l=>!l.href.includes('/'+sku+'.html'))) break;
                            const prices=lines.filter(x=>/[¥￥]/.test(x));
                            const title=a.title || a.querySelector('img')?.alt || lines.find(x=>x.length>=10 && !/[¥￥]/.test(x));
                            if(title && prices.length) return [{sku,title,price:prices.join(' '),seller:''}];
                        }
                        return [];
                    })""")
                for reply in replies:
                    with suppress(Error, ValueError, TypeError, AttributeError):
                        projected = search_cards(await reply.json())
                        if projected:
                            cards = projected + cards
                            break
                if not cards:
                    raise Stop("京东搜索页未返回可识别的商品列表")
                rows = listings(task, cards)
                if not rows:
                    raise Stop("京东列表已读取，未匹配型号或预算")
                return rows
            if detail_url(page.url, "京东") != url:
                raise Stop("京东 SKU 已变化")
            html = await page.locator("body").evaluate("""body=>{
                const copy=document.createElement('main');
                for(const n of body.querySelectorAll('.sku-name,.selected,.p-price,.shop-name,.J-hove-wrap,h1,[itemprop=price],[itemprop=seller]')){
                    if(!n.offsetWidth || !n.offsetHeight) continue;
                    const el=n.cloneNode(false);
                    el.textContent=n.innerText;
                    copy.appendChild(el);
                }
                return copy.outerHTML;
            }""")
            return product(task, "京东", document(html), url)
        finally:
            with suppress(Error):
                await page.close()

    async def read(self, reader, task):
        self.check_limit()
        if not await self.authenticated():
            raise Stop("登录失效，请重新连接")
        cards = []
        if task.direct:
            url = detail_url(task.direct, "京东")
            if not url:
                raise Stop("无效京东链接")
        else:
            cards = await self.open_page(reader, task, task.entry("京东"), CARDS)
            if not cards:
                return []
            url = cards[0]["url"]
        if not reader.details:
            return cards
        reader.details -= 1
        try:
            detail = await self.open_page(
                reader, task, url, ".p-price,[itemprop=price]"
            )
        except (TimeoutError, Stop) as exc:
            if not cards or re.search("失效|验证|访问频繁|拒绝", str(exc)):
                raise
            cards[0]["excerpt"] += " · 详情未能核实"
            return cards
        if detail:
            if (
                cards
                and (shown := cards[0].get("display_cents"))
                and shown != detail[0]["price_cents"]
            ):
                detail[0]["excerpt"] += (
                    f" · 搜索页展示价￥{shown / 100:.2f}，两页价格不同"
                )
            return detail + cards[1:]
        if not cards:
            raise Stop("详情未核实规格、店铺或唯一标价")
        return cards
