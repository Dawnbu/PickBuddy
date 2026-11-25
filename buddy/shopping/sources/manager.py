"""The external tool boundary for live shopping and the standalone diagnostics CLI."""

import asyncio
import os
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from functools import partial

from buddy.agent.harness import usage
from buddy.agent.harness.guard import Policy, ToolFault
from buddy.shopping.tools import REVIEW

from . import web
from .channels import Access, Lookup, resolve
from .extract import unique
from .fetch import Reader
from .jd import title_match
from .planning import JD_GUIDE, MALLS, PRODUCT, RESEARCH, SITES, detail_url, norm


@dataclass(frozen=True)
class Tool:
    role: str
    sites: frozenset[str]


TOOLS = {
    "search_products": Tool(PRODUCT, frozenset((*MALLS, JD_GUIDE))),
    "search_reviews": Tool(RESEARCH, frozenset(SITES).difference(MALLS, {JD_GUIDE})),
}
ROLE_TOOLS = {spec.role: name for name, spec in TOOLS.items()}


class ToolManager:
    """One run, one set of role budgets and one provider selection boundary."""

    @classmethod
    def for_run(cls, body, store, gates, owner):
        state = store.state
        settings = state["agent"]
        # Authenticated sources share the existing 30 s network window.
        # Extend only the stock 8 s search deadline on this request's settings copy.
        policies = dict(settings["tool_policies"])
        access = Access.for_request(owner, body.text)
        for tool, spec in TOOLS.items():
            if access.authenticated(spec.sites) and policies[tool]["timeout"] == 8:
                policies[tool] = dict(policies[tool], timeout=26)
        settings = state["agent"] = dict(settings, tool_policies=policies)
        return cls(
            settings,
            gates,
            store.check,
            store.progress,
            body.allow_search and access.allow_fallback,
            state=state,
            access=access,
        )

    @staticmethod
    def validate(tool, task):
        spec = TOOLS.get(tool)
        if (
            not spec
            or task.role != spec.role
            or not task.sites
            or not set(task.sites) <= spec.sites
        ):
            raise PermissionError("工具或站点超出角色权限")
        if task.direct and (
            len(task.sites) != 1
            or detail_url(task.direct, task.sites[0]) != task.direct
        ):
            raise PermissionError("商品或内容链接与站点不符")

    def has_searched(self, role):
        return role in self.latest

    def recover(self, role):
        return self.partial.pop(role, [])

    async def finish(self, role, required=()):
        task = self.latest.get(role)
        if not task:
            return []
        missing = set(required).difference(task.sites)
        if missing:
            for site in missing:
                self.coverage.setdefault(site, "未完成指定来源，未调用兜底")
            return []
        return await self._fallback(task)

    def __init__(
        self,
        settings,
        gates,
        check,
        progress,
        allow_search,
        *,
        state=None,
        access=None,
    ):
        self.access = access or Access()
        self.settings = settings
        self.gates = gates
        self.check = check
        self.progress = progress
        self.reader = Reader(check)
        self.state = (
            state
            if state is not None
            else {
                "tools": 0,
                "tasks": {role: {"role": role} for role in (PRODUCT, REVIEW)},
            }
        )
        self.latest = {}
        self.partial = {}
        self.blocked = set()
        self.api_attempts = set()
        self.elapsed = 0
        self.inflight = 0
        self.allow_search = allow_search
        self.attempted = set()
        self.hits = set()
        self.coverage = {}
        self.visited = set()

    @asynccontextmanager
    async def network_window(self, timeout):
        # Measure the union of concurrent network intervals, excluding LLM time.
        now = time.monotonic()
        if not self.inflight:
            self.started = now
        self.inflight += 1
        try:
            remaining = 30 - self.elapsed - (now - self.started)
            if remaining <= 0:
                raise TimeoutError
            async with asyncio.timeout(min(remaining, timeout)):
                yield
        finally:
            self.inflight -= 1
            if not self.inflight:
                self.elapsed += time.monotonic() - self.started

    def seconds_left(self):
        running = time.monotonic() - self.started if self.inflight else 0
        return max(0, int(30 - self.elapsed - running))

    def remaining(self, task):
        role = REVIEW if task.role == RESEARCH else PRODUCT
        return usage.tool_limit(self.settings, role) - usage.tool_count(
            self.state, role
        )

    def charge(self, task):
        self.check()
        role = REVIEW if task.role == RESEARCH else PRODUCT
        current = next(
            t for t in reversed(self.state["tasks"].values()) if t["role"] == role
        )
        usage.charge(self.state, current, usage.tool_limit(self.settings, role))

    def pending(self, task):
        return [
            s
            for s in task.sites
            if (task.role, s, norm(task.direct or task.keywords(s))) not in self.visited
        ]

    async def site(self, task, name):
        tool = ROLE_TOOLS[task.role]
        timeout = self.settings.get("tool_policies", {}).get(tool, {}).get("timeout", 8)
        deadline = time.monotonic() + timeout
        ctx = Lookup(
            task=task,
            site=name,
            access=self.access,
            reader=self.reader,
            coverage=self.coverage,
            remaining=lambda: self.remaining(task),
            charge=lambda: self.charge(task),
            seconds=lambda: min(self.seconds_left(), deadline - time.monotonic()),
        )
        return await resolve(ctx, self.api_attempts, self.progress)

    async def run(self, task, *, defer=False):
        if not task.sites:
            return []
        tool = ROLE_TOOLS.get(task.role)
        self.validate(tool, task)
        if not self.pending(task) or self.remaining(task) <= 0:
            return []
        try:
            rows, _ = await self.gates[tool].execute(
                partial(self.invoke, tool, task),
                lambda _: self.charge(task),
                Policy(**self.settings["tool_policies"][tool]),
            )
        except ToolFault as exc:
            for name in task.sites:
                self.coverage.setdefault(name, "工具未完成 " + exc.code)
            return self.recover(task.role)
        if not defer:
            extra = await self.finish(task.role)
            rows = rows[: 6 - len(extra)] + extra
        return rows

    async def invoke(self, tool, task):
        self.validate(tool, task)
        names = list(dict.fromkeys(self.pending(task)))
        if not names:
            return []
        if (
            "京东" in names
            and JD_GUIDE not in names
            and not task.direct
            and not task.live_only
        ):
            names.append(JD_GUIDE)
        self.check()
        rows = []

        unfinished = set(names)

        async def collect_site(name):
            rows.extend(await self.site(task, name))
            unfinished.discard(name)

        # Gate owns the tool deadline. The separate window only bounds total network time.
        self.partial.pop(task.role, None)
        try:
            async with self.network_window(30), asyncio.TaskGroup() as group:
                for name in names:
                    group.create_task(collect_site(name))
        except (TimeoutError, asyncio.CancelledError) as exc:
            self.blocked.add(task.role)
            for name in unfinished:
                if name in self.coverage:
                    if "补查超时" not in self.coverage[name]:
                        self.coverage[name] += " · 补查超时"
                else:
                    self.coverage[name] = "工具未完成 TOOL_TIMEOUT"
            if isinstance(exc, asyncio.CancelledError):
                # Propagate cancellation. Only a confirmed Gate timeout may recover these rows.
                if rows:
                    self.partial[task.role] = self.completed(task, names, rows)
                raise
        return self.completed(task, names, rows)

    def completed(self, task, names, rows):
        self.visited.update(
            (task.role, s, norm(task.direct or task.keywords(s))) for s in names
        )
        prior = self.latest.get(task.role)
        sites = tuple(dict.fromkeys((prior.sites if prior else ()) + tuple(names)))
        # Keep the original search intent when later calls probe narrower sources.
        self.latest[task.role] = replace(prior or task, sites=sites)
        if any("预算不足" in self.coverage.get(s, "") for s in names):
            self.blocked.add(task.role)
        # A slow direct quote must not be pushed out by six earlier index leads.
        rows.sort(
            key=lambda row: (
                "price_cents" not in row,
                "api_cents" not in row,
                "display_cents" not in row,
                "reference_prices_cents" in row,
                -sum(title_match(term, row["excerpt"]) for term in task.ranking_terms)
                if "union_cents" in row or "reference_cents" in row
                else 0,
            )
        )
        if rows and (
            not task.needs_quote
            or any("price_cents" in row or row.get("api_cents") for row in rows)
        ):
            self.hits.add(task.role)
        return list(unique(rows))[:6]

    async def _fallback(self, task):
        if (
            task.role in self.blocked
            or not task.sites
            or task.role in self.hits
            or task.role in self.attempted
        ):
            return []
        for name in task.sites:
            status = self.coverage.get(name, "")
            if not status or "预算不足" in status or status.startswith("工具未完成"):
                return []
        label = "Tavily · " + ("商品" if task.role == PRODUCT else "研究")
        if (
            not self.allow_search
            or self.remaining(task) <= 0
            or not os.getenv("TAVILY_API_KEY")
        ):
            self.coverage[label] = (
                "用户关闭"
                if not self.allow_search
                else "未配置"
                if not os.getenv("TAVILY_API_KEY")
                else "预算不足"
            )
            return []
        self.check()
        self.attempted.add(task.role)
        self.progress(label + "，原站无有效结果，正在检索")

        async def search():
            return await web.tavily(task)

        try:
            async with self.network_window(6.5):
                rows, _ = await web.SEARCH.execute(search, lambda _: self.charge(task))
            self.coverage[label] = "仅有搜索线索" if rows else "无匹配摘要"
            return list(unique(rows))
        except TimeoutError:
            self.coverage[label] = "搜索超时"
            return []
        except ToolFault as exc:
            self.coverage[label] = {
                401: "密钥无效",
                403: "访问被拒绝",
                429: "请求受限",
                432: "额度不足",
            }.get(
                exc.details.get("upstream_status"),
                "搜索超时" if exc.code == "TOOL_TIMEOUT" else "搜索不可用",
            )
            return []
