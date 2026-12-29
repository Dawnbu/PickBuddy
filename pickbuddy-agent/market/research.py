"""The existing Coordinator/child-task runtime with five read-only market tools."""

import asyncio
import re
import time

from psycopg.types.json import Jsonb

from buddy.agent.config import defaults
from buddy.agent.harness import usage
from buddy.agent.harness.guard import Gate, Policy
from buddy.agent.runtime import Runtime
from buddy.agent.transient import Transient
from buddy.shopping.tools import PRODUCT, REVIEW, ROOT, permissions

from . import discovery, models, planning, preferences, product_sources, tracing
from .criteria import budget, specs
from .criteria import category as category
from .memory import Conversation, history
from .policy import memory_candidate as memory_candidate
from .policy import rerank as rerank
from .search import recall
from .storage import connect, event, java, read_post


class Market:
    PRODUCT, REVIEW, ROOT, permissions = PRODUCT, REVIEW, ROOT, permissions

    def __init__(self, request, preference):
        self.q = request["question"]
        self.uid = request["uid"]
        self.ref = 0
        self.article = request["params"].get("article")
        self.names = []
        self.cat, self.sub, self.term = "", "", ""
        self.cap = budget(self.q)
        self.specs = specs(self.q)
        self.features = set(re.findall("纯棉|男装|女装|无芯|有芯", self.q))
        self.brand = ""
        self.preference = preference
        self.products = []
        self.engine = request.get("model_ref", "")
        self.candidates, self.hits, self.visited = [], [], []
        self.grants = {}
        self.only_knowledge = bool(
            re.search("只看知识|只查资料|只看文章|不推荐商品|只研究知识", self.q)
        )
        self.sources = []
        self.external = False
        self.models = []
        self.related = set()
        self.routes = request.get("routes", [])
        self.web_enabled = request.get("web_enabled", False)
        self.snapshots, self.studied = {}, []
        self.product_attempted = False
        self.web_hits, self.source_errors = None, []
        local_only = bool(re.search("只看社区|只看口碑|只查站内|不联网", self.q))
        self.technical = bool(discovery.TECH.search(self.q)) and not local_only
        self.cat = category(self.q)
        if local_only or (
            (self.technical or discovery.REVIEWS.search(self.q))
            and not discovery.SHOP.search(self.q)
            and not discovery.PRICE_ONLY.search(self.q)
        ):
            self.only_knowledge = True
        self.clarify = not (
            self.cat
            or request["params"].get("kind") == "skip"
        )

    def outside_catalog(self, r):
        return self.external

    def requires_search(self, r):
        return bool(self.ref or self.models or self.only_knowledge)

    def missing_jobs(self, r, n):
        if not r.get("memory_command"):
            jobs = {}
            if (
                self.technical
                or self.only_knowledge
                or (discovery.REVIEWS.search(self.q) and not discovery.PRICE_ONLY.search(self.q))
            ) and "search_reviews" not in self.visited:
                jobs[REVIEW] = "查站内体验和所需专业资料"
            if (
                not self.only_knowledge
                and (self.cat or discovery.SHOP.search(self.q) or "://" in self.q)
                and "search_products" not in self.visited
            ):
                jobs[PRODUCT] = "查询商品价格，按用户预算和需求比较候选款式"
            return jobs
        return {}

    def delegate(self, r, a):
        return planning.delegate(self, a)

    def instruction(self, role, r):
        return planning.instruction(role, self.web_enabled)

    def context(self, r, t):
        return planning.context(self, r, t)

    def tool_args(self, r, t, tool, args):
        return planning.arguments(self, tool, args)

    def decision_hint(self, r, d):
        return (r.get("result") or {}).get("decisionHint")

    def execute(self, tool, args, r):
        query = args["query"]

        def include(p):
            return not args["ids"] or str(p["id"]) in args["ids"]

        if tool == "search_products":
            if self.only_knowledge:
                raise ValueError("本轮只查资料")
            # A timed-out thread may still be running when the runtime retries.
            if self.product_attempted:
                return self.candidates
            timeout = (
                r.get("agent", {})
                .get("tool_policies", {})
                .get("search_products", {})
                .get("timeout", 30)
            )

            async def lookup():
                async with asyncio.timeout(max(0.001, timeout - 0.5)):
                    return await discovery.products(self, query)

            self.product_attempted = True
            try:
                return asyncio.run(lookup())
            except ValueError:
                self.source_errors.append("商品检索参数或返回数据无效")
                raise
            except (discovery.Stop, discovery.httpx.HTTPError, TimeoutError) as exc:
                reason = "请求超时" if isinstance(exc, TimeoutError) else "连接失败"
                if isinstance(exc, discovery.Stop):
                    reason = str(exc)
                self.source_errors.append("外部商品查询失败，" + reason)
                r["gaps"].append(self.source_errors[-1])
                return []
        if tool in ("get_product_detail", "calculate_offers"):
            return [p for p in self.candidates if include(p)]
        if tool == "search_reviews":
            hits = recall(" ".join([self.q, self.sub, query]), args["category"])
            hits = [p for p in hits if self.sub in p["title"]] or hits
            if self.article:
                from .search import referenced

                post = referenced(self.article, query)
                if post:
                    hits = [post] + [x for x in hits if x["id"] != post["id"]]
            if self.technical and not self.web_enabled and self.web_hits is None:
                self.web_hits = []
                r["gaps"].append("专业联网搜索已关闭，仅可参考站内资料")
            if self.technical and self.web_enabled:
                if self.web_hits is None:
                    self.web_hits = []
                    try:
                        self.web_hits = discovery.technical(query or self.q)
                    except (discovery.Stop, discovery.httpx.HTTPError, ValueError):
                        self.source_errors.append("专业资料搜索不可用")
                        r["gaps"].append(self.source_errors[-1])
                hits += self.web_hits
            return hits
        if tool == "get_review_detail":
            return [
                p
                for p in self.hits
                if include(p)
                and ("postId" not in p or read_post(p["postId"], p["version"]))
            ]
        raise PermissionError()

    def observe(self, r, t, items, info):
        tool = info["tool"]
        self.visited.append(tool)
        for item in items:
            if "postId" in item:
                self.grants[str(item["postId"])] = item["version"]
        attr = {
            "search_products": "candidates",
            "calculate_offers": "products",
            "search_reviews": "hits",
            "get_review_detail": "sources",
        }.get(tool)
        if attr:
            setattr(self, attr, items)
        if tool == "search_products" and "calculate_offers" not in self.visited:
            # Online offers already contain a validated SKU, price and URL.
            self.products = items
        if tool in ("get_product_detail", "calculate_offers"):
            self.studied.extend(p["id"] for p in items if p["id"] not in self.studied)
        rows = [planning.brief(x) for x in items]
        t["observations"].append(dict(tool=tool, result=rows, args=info["args"]))
        r["evidence"].update({str(row["id"]): row for row in rows})

    def finish(self, r, a):
        answer = planning.finish(self, r, a)
        self.studied.extend(i for i in a.recommend if i not in self.studied)
        return answer


GATES = {name: Gate(Policy.load()) for tools in permissions.values() for name in tools}
SAVED = (
    "product_attempted",
    "snapshots",
    "studied",
    "web_hits",
    "source_errors",
    "grants",
    "cat",
    "sub",
    "cap",
    "brand",
    "preference",
    "products",
    "sources",
    "hits",
    "candidates",
    "visited",
)


def evidence_pointers(value):
    if isinstance(value, list):
        return [evidence_pointers(v) for v in value]
    if not isinstance(value, dict):
        return value
    if "excerpt" in value and str(value.get("id", "")).startswith("post-"):
        return {
            **{k: v for k, v in value.items() if k != "excerpt"},
            "excerpt_length": len(value["excerpt"]),
        }
    return {k: evidence_pointers(v) for k, v in value.items()}


def hydrate_pointers(value, articles):
    if isinstance(value, list):
        for v in value:
            hydrate_pointers(v, articles)
    elif isinstance(value, dict):
        if "excerpt_length" in value and str(value.get("id", "")).startswith("post-"):
            start = value["offset"]
            value["excerpt"] = articles[value["id"]]["body"][
                start : start + value.pop("excerpt_length")
            ]
        else:
            for v in value.values():
                hydrate_pointers(v, articles)


class RunStore(Transient):
    def __init__(self, b, market, config):
        self.market = market
        self.b = b
        super().__init__(
            b["rid"], market.q, ROOT, config, self.guard, lambda label: None
        )

    def guard(self):
        if self.state["state"] == "Failed":
            raise PermissionError()
        java.get(f"runs/{self.b['rid']}/context").raise_for_status()
        with connect() as c:
            if preferences.clock(c, self.market.uid) != self.market.memory.epoch:
                raise PermissionError()
        if any(
            not read_post(pid, version) for pid, version in self.market.grants.items()
        ):
            raise PermissionError()

    def update(self, rid, kind, label, *args, **details):
        r = super().update(rid, kind, label, *args, **details)
        m = self.market
        if kind == "tool_start":
            step = self.trace[-1]
            tracing.tool_context.set(
                (rid, {k: step[k] for k in ("task", "operation_id", "attempt", "seq")})
            )
        snapshot = dict(
            saved=time.time(),
            run=r,
            trace=self.trace,
            market={k: getattr(m, k) for k in SAVED},
            avoid=list(m.memory.avoid),
            no_in_ear=m.memory.no_in_ear,
            forget=m.memory.forget,
        )
        with connect() as c:
            if preferences.clock(c, m.uid, True) != m.memory.epoch:
                raise PermissionError()
            c.execute(
                """INSERT INTO agent_checkpoint(rid,uid,sid,selection,epoch,snapshot)
                VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT(rid) DO UPDATE SET snapshot=excluded.snapshot""",
                (
                    rid,
                    m.uid,
                    m.memory.request["sid"],
                    m.engine,
                    m.memory.epoch,
                    Jsonb(evidence_pointers(snapshot)),
                ),
            )
            if (
                kind
                in (
                    "start",
                    "model_start",
                    "tool_start",
                    "join",
                    "recovery",
                    "memory_start",
                )
                and r["state"] != "Completed"
            ):
                role = self.trace[-1]["role"]
                event(
                    c,
                    "run.progress",
                    dict(**self.b, label=role + " · " + label, state="Running"),
                )
        return r

    def resume(self, cp):
        m = self.market
        if not cp or cp["epoch"] != m.memory.epoch or cp["selection"] != m.engine:
            self.stop(
                self.b["rid"], "Failed", "上次调用中断，请重新提交。", code="STALE"
            )
            return
        x = cp["snapshot"]
        articles = {
            f"post-{pid}": read_post(pid, v) for pid, v in x["market"]["grants"].items()
        }
        if not all(articles.values()):
            self.stop(
                self.b["rid"], "Failed", "引用已撤回，请重新研究", code="SOURCE_REVOKED"
            )
            return
        hydrate_pointers(x, articles)
        self.state = x["run"]
        self.state["elapsed"] += max(0, x["saved"] - self.state["clock"])
        self.state["clock"] = time.time()
        self.trace = x["trace"]
        for key in SAVED:
            if key in x["market"]:
                setattr(m, key, x["market"][key])
        m.memory.avoid = set(x["avoid"])
        m.memory.no_in_ear = x["no_in_ear"]
        m.memory.forget = x["forget"]
        if any(t.get("inflight") for t in self.state["tasks"].values()):
            self.stop(
                self.b["rid"],
                "Failed",
                "模型调用中断，请核对费用后再重试。",
                code="BILLING_UNCERTAIN",
            )


def active(c):
    row = c.execute(
        """SELECT version,settings FROM agent_active a JOIN agent_configs b ON a.config=b.id"""
    ).fetchone()
    config = row["settings"] if row else defaults()
    if not row or row["version"] == 1:
        config = defaults()
        config["tool_policies"]["search_products"]["timeout"] = 30
        override = c.execute("SELECT options FROM settings WHERE uid=0").fetchone()
        if override:
            config["limits"]["tools"] = min(
                config["limits"]["tools"], override["options"]["tools"]
            )
    return dict(id=row["version"] if row else 1, config=config)


async def research(b, interrupted=False):
    rid = b["rid"]
    response = java.get(f"runs/{rid}/context")
    if response.status_code == 404:
        return None
    r = response.raise_for_status().json()
    ref = r.get("model_ref", "")
    with connect() as c:
        choices = models.choices(c, r["uid"])
        options = dict(models.options(c, r["uid"]), model=ref)
        epoch, old = history(c, r, options)
        version = active(c)
        r["routes"] = product_sources.routes(c)
        r["web_enabled"] = discovery.web_enabled(c)
        cp = c.execute(
            "SELECT * FROM agent_checkpoint WHERE rid=%s AND uid=%s AND sid=%s",
            (rid, r["uid"], r["sid"]),
        ).fetchone()
    market = Market(r, "")
    r.pop("routes", None)
    market.display_model = choices["labels"].get(ref, "未配置")
    market.memory = Conversation(market, r, options, epoch, old)
    config = version["config"]
    if ref != "system":
        for role in config["roles"].values():
            role.update(
                model="personal" if ref.startswith("personal:") else ref,
                input_price=None,
                output_price=None,
                cached_price=None,
            )
    store = RunStore(b, market, config)
    store.state.update(
        personal=ref.startswith("personal:"),
        model_target="local" if ref != "system" else "system",
        revision=version["id"],
        skipped=r["params"].get("kind") == "skip",
    )
    if ref not in choices["models"]:
        store.stop(
            rid, "Failed", "模型尚未配置或已失效，请重新选择。", code="MODEL_CONFIG"
        )
    elif cp or interrupted:
        store.resume(cp)
    else:
        market.memory.attach(store.state)

    async def decide(instructions, context):
        return await models.complete(
            ref,
            instructions,
            context,
            uid=market.uid,
            guard=store.guard,
            target=store.state["agent"]["roles"][context["role"]],
        )

    await Runtime(market, decide, store=store, gates=GATES).run(rid)
    state = store.state
    if state["state"] == "Completed" and any(
        not read_post(pid, version) for pid, version in market.grants.items()
    ):
        state["result"] = None
        store.stop(rid, "Failed", "引用已撤回，请重新研究", code="SOURCE_REVOKED")
    answer = state["result"] or dict(
        text=state.get("question") or (state["gaps"] or ["研究未完成，请重试。"])[-1]
    )
    if state["state"] in ("Completed", "Failed"):
        if market.source_errors and (
            (market.product_attempted and not market.snapshots)
            or not (market.products or market.sources)
        ):
            reason = market.source_errors[0]
            if market.product_attempted and not market.snapshots:
                reason = next(
                    (e for e in market.source_errors if e.startswith("外部商品查询失败")),
                    reason,
                )
                if "采集失败" in reason or "超时" in reason or "连接失败" in reason:
                    reason = "这次没能从商品平台取到报价。可以稍后重新研究，或直接贴商品链接查价。"
            if state["state"] == "Completed":
                store.stop(rid, "Failed", reason, code="SOURCE_UNAVAILABLE")
            answer = {"text": reason}
        elif state["state"] == "Completed":
            answer["_observed"] = discovery.observations(market)
    answer.update(
        grants=market.grants,
        engine=market.display_model,
        revision=state["revision"],
        memoryAction=market.memory.command in ("save", "forget"),
        usedMemory=bool(state.get("memory_refs")),
        memoryCount=len(state.get("memory_refs", {})),
        recentTurns=len(state.get("recent", [])),
        hasSummary=bool(state.get("summary")),
        **usage.details(state),
    )
    return r, state["state"], answer, store.trace, market.memory, state
