"""Bounded, authorized HTTPS reads. Browser routes use the same checked transport."""

import asyncio
import os
import re
import time
from collections import defaultdict
from urllib.parse import urljoin, urlsplit

import httpx
from playwright.async_api import Error as BrowserError
from playwright.async_api import async_playwright
from protego import Protego

from buddy.agent.harness.guard import Gate, Policy, ToolFault
from buddy.llm.client import ModelUnavailable
from buddy.llm.profiles import resolve

from .extract import BLOCKED, document, text
from .planning import PRODUCT, RESEARCH, SITES, detail_url

AGENT = "PickBuddy"
# Wait for content, not the app shell. This is used only on permitted pages.
READY = {
    "淘宝": (
        "a[href*='item.taobao.com/item.htm']",
        ".tb-main-title,.tb-title,[class*='mainTitle'],[itemprop=name]",
    ),
    "拼多多": (
        "a[href*='goods.html']",
        ".goods-name,[data-testid='goods-name'],[itemprop=name]",
    ),
    "小红书": (
        "a[href*='/explore/'],a[href*='/search_result/']",
        "#detail-desc,.note-content",
    ),
    "知乎": (
        "a[href*='/answer/'],a[href*='zhuanlan.zhihu.com/p/']",
        ".RichContent-inner,.Post-RichText",
    ),
}


def target_selector(name, url):
    if name not in READY:
        return "h1,article,main,table,.sku-name"
    return READY[name][int(bool(detail_url(url, name)))]


HOSTS = defaultdict(lambda: Gate(Policy(concurrent=1, timeout=6)))
LAST = {}


class Stop(Exception):
    pass


async def read(url, limit):
    target = httpx.URL(url)
    # Only a constant registry URL may use system routing for its public policy.
    # User and page-derived URLs always require pinned public DNS.
    policy_url = any(
        url == f"https://{h}/robots.txt" for site in SITES.values() for h in site.hosts
    )
    try:
        ip = target.host if policy_url else await resolve(target.host)
    except ModelUnavailable:
        raise Stop("未解析到公网地址") from None
    async with (
        httpx.AsyncClient(timeout=4, trust_env=False) as client,
        client.stream(
            "GET",
            target.copy_with(host=ip),
            headers={
                "Host": target.host,
                "User-Agent": AGENT,
                "Accept-Encoding": "identity",
            },
            extensions={"sni_hostname": target.host},
        ) as res,
    ):
        if res.is_redirect:
            return "", b"", res.headers.get("location", "")
        res.raise_for_status()
        data = bytearray()
        if res.headers.get("content-encoding", "identity") != "identity":
            raise Stop("响应编码异常")
        async for chunk in res.aiter_raw():
            data.extend(chunk)
            if len(data) > limit:
                raise Stop("页面过大")
        return res.headers.get("content-type", "").lower(), bytes(data), ""


class Reader:
    def __init__(self, check):
        self.check = check
        self.slots = asyncio.Semaphore(4)
        self.rules = {}
        self.locks = defaultdict(asyncio.Lock)
        self.left = {PRODUCT: 7, RESEARCH: 10}
        self.details = 4
        self.renders = 2
        self.allowed = {
            s.strip() for s in os.getenv("LIVE_ALLOWED_HOSTS", "").split(",")
        }

    async def get(self, url, delay=2, limit=2 * 1024 * 1024):
        host = urlsplit(url).hostname

        async def request():
            await asyncio.sleep(max(0, LAST.get(host, 0) + delay - time.monotonic()))
            async with self.slots:
                self.check()
                LAST[host] = time.monotonic()
                try:
                    return await read(url, limit)
                except Stop as reason:
                    return reason

        try:
            result, _ = await HOSTS[host].execute(request, lambda _: None)
            if isinstance(result, Stop):
                raise result
            return result
        except ToolFault as exc:
            raise Stop(
                {
                    "TOOL_BUSY": "站点繁忙",
                    "TOOL_CIRCUIT_OPEN": "站点熔断",
                    "TOOL_TIMEOUT": "站点超时",
                    "TOOL_REJECTED": "站点拒绝",
                }.get(exc.code, "站点不可用")
            ) from None

    async def permitted(self, name, url):
        u = urlsplit(url)
        if (
            u.scheme != "https"
            or u.netloc not in SITES[name].hosts
            or "\\" in url
            or any(c.isspace() for c in url)
        ):
            raise Stop("地址不在范围")
        host = u.netloc
        async with self.locks[host]:
            if host not in self.rules:
                self.rules[host] = None
                mime, body, redirect = await self.get(
                    f"https://{host}/robots.txt", limit=512000
                )
                if (
                    redirect
                    or "text/plain" not in mime
                    or b"user-agent:" not in body.lower()
                ):
                    raise Stop("访问规则待核实")
                rules = Protego.parse(body.decode("utf8", "replace"))
                self.rules[host] = rules
            rules = self.rules[host]
        if not rules or not rules.can_fetch(url, AGENT):
            raise Stop("限制访问")
        # JD publishes these read-only routes and reuse criteria in /llms.txt.
        if host == "dir.jd.com":
            if not (
                (
                    u.path == "/search"
                    and re.fullmatch(r"q=[a-zA-Z0-9%.+_~-]{1,1000}", u.query)
                )
                or (
                    re.fullmatch(r"/(?:guide|comparison|wiki)/[a-zA-Z0-9_-]+", u.path)
                    and not u.query
                )
            ):
                raise Stop("非公开指南路径")
        elif host not in self.allowed:
            raise Stop("未确认站点许可")
        rate = rules.request_rate(AGENT)
        return max(
            2,
            rules.crawl_delay(AGENT) or 0,
            rate.seconds / rate.requests if rate and rate.requests else 0,
        )

    def spend(self, role):
        if self.left[role] <= 0:
            raise Stop("页面预算不足")
        self.left[role] -= 1

    async def page(self, task, name, url):
        for _ in range(3):
            delay = await self.permitted(name, url)
            self.spend(task.role)
            mime, data, redirect = await self.get(url, delay)
            if not redirect:
                break
            url = urljoin(url, redirect)
        else:
            raise Stop("跳转过多")
        if "text/html" not in mime:
            raise Stop("不支持的内容")
        soup = document(data)
        if BLOCKED.search(text(soup)[:400]) or soup.select_one("input[type=password]"):
            raise Stop("需要验证")
        if (
            soup.select_one("#app,#__next,#root")
            and not soup.select_one(target_selector(name, url))
            and (
                not text(soup.body)
                or not soup.select_one("h1,article,table")
                and len(text(soup.body)) < 160
            )
            and self.renders
        ):
            self.renders -= 1
            self.spend(task.role)
            try:
                async with asyncio.timeout(6):
                    soup = await self.render(name, url, data, mime)
            except (BrowserError, TimeoutError, OSError):
                raise Stop("动态页面不可用") from None
            if BLOCKED.search(text(soup)[:400]):
                raise Stop("需要验证")
        return soup, url

    async def render(self, name, url, data, mime):
        # Fulfil the initial navigation from memory. Never give a browser network access.
        count = 0
        remaining = 4 * 1024 * 1024

        async def route(r):
            nonlocal count, remaining
            req = r.request
            if req.resource_type == "document" and req.url == str(httpx.URL(url)):
                return await r.fulfill(
                    body=data,
                    content_type=mime,
                    headers={
                        "Content-Security-Policy": "default-src 'none'; script-src 'self' 'unsafe-inline'; connect-src 'self'; base-uri 'none'"
                    },
                )
            if (
                req.method != "GET"
                or req.resource_type not in ("script", "fetch", "xhr")
                or count >= 20
                or remaining <= 0
            ):
                return await r.abort()
            count += 1
            try:
                delay = await self.permitted(name, req.url)
                kind, body, redirect = await self.get(req.url, delay, remaining)
                remaining -= len(body)
                if (
                    not redirect
                    and remaining >= 0
                    and ("javascript" in kind or "json" in kind)
                ):
                    return await r.fulfill(body=body, content_type=kind)
            except Stop:
                pass
            await r.abort()

        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                channel="msedge" if os.name == "nt" else None
            )
            try:
                ctx = await browser.new_context(
                    service_workers="block", accept_downloads=False, user_agent=AGENT
                )
                await ctx.route("**/*", route)
                await ctx.route_web_socket("**/*", lambda ws: ws.close())
                page = await ctx.new_page()
                await page.goto(url, wait_until="domcontentloaded")
                await page.locator(target_selector(name, url)).first.wait_for(
                    state="visible"
                )
                html = await page.content()
                if len(html.encode()) > 2 * 1024 * 1024:
                    raise Stop("页面过大")
                return document(html)
            finally:
                await browser.close()
