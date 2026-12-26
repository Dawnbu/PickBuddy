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
from .criteria import budget, specs, topic
from .criteria import category as category
from .memory import Conversation, history
from .policy import memory_candidate as memory_candidate
from .policy import rerank as rerank
from .search import recall, tokens
from .storage import connect, event, java, read_post


def catalog(**filters):
    return java.post("catalog/search", json=filters).raise_for_status().json()


class Market:
    PRODUCT, REVIEW, ROOT, permissions = PRODUCT, REVIEW, ROOT, permissions

    def __init__(self, request, preference):
        self.q = request["question"]
        self.uid = request["uid"]
        self.ref = int(request["params"].get("listingId") or 0)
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
        self.external = bool(
            re.search(
                r"https?://|爬虫|小红书|京东|淘宝|联网搜索|web search|MCP",
                self.q,
                re.IGNORECASE,
            )
        )
        self.models = []
        self.related = set()
        self.online = request.get("online", False)
        self.routes = request.get("routes", [])
        self.web_enabled = request.get("web_enabled", False)
        self.snapshots, self.studied = {}, []
        self.product_attempted = False
        self.web_hits, self.source_errors = None, []
        local_only = bool(re.search("只看社区|只看口碑|只查站内|不联网", self.q))
        self.technical = (
            self.online
            and bool(discovery.TECH.search(self.q))
            and not local_only
        )
        if self.online:
            self.external = False
            self.ref = 0
            self.cat = category(self.q)
            if local_only or (
                (self.technical or discovery.REVIEWS.search(self.q))
                and not discovery.SHOP.search(self.q)
            ):
                self.only_knowledge = True
        elif not self.external and not self.ref:
            names = self.names = java.get("catalog/models").raise_for_status().json()
            self.cat, self.sub, self.term = topic(self.q, names)
            brands = {
                p["brand"]
                for p in names
                if len(p["brand"]) >= 2 and p["brand"].casefold() in self.q.casefold()
            }
            if len(brands) == 1:
                self.brand = brands.pop()
                categories = {p["category"] for p in names if p["brand"] == self.brand}
                if not self.cat and len(categories) == 1:
                    self.cat = categories.pop()
            clean = lambda x: re.sub(r"[\s-]+", "", x.lower())
            matches = sorted(
                [
                    p
                    for p in names
                    if clean(p["model"]) and clean(p["model"]) in clean(self.q)
                ],
                key=lambda p: -len(p["model"]),
            )
            for match in matches:
                if not any(
                    clean(match["model"]) in clean(other) for other in self.models
                ):
                    self.models.append(match["model"])
            if self.models:
                self.cat = matches[0]["category"]
                self.sub = matches[0].get("subcategory", "")
                self.term = ""
            if self.sub and self.term:
                self.related = {
                    p["subcategory"]
                    for p in names
                    if p["category"] == self.cat
                    and (
                        self.term in p["subcategory"]
                        or self.term in (p.get("topicTerms") or "")
                    )
                }
                if len(self.related) > 1:
                    self.sub = ""
                else:
                    self.related.clear()
        if self.ref:
            single = catalog(listingId=self.ref, uid=self.uid)
            if single:
                self.cat = single[0]["category"]
                self.sub = single[0].get("subcategory", "")
                self.q += " " + single[0]["model"]
        self.clarify = not (
            self.cat
            or self.ref
            or self.external
            or request["params"].get("kind") == "skip"
        )

    def outside_catalog(self, r):
        return self.external

    def requires_search(self, r):
        return bool(self.ref or self.models or self.only_knowledge)

    def missing_jobs(self, r, n):
        if self.online and not r.get("memory_command"):
            jobs = {}
            if (
                self.technical
                or self.only_knowledge
                or discovery.REVIEWS.search(self.q)
            ) and "search_reviews" not in self.visited:
                jobs[REVIEW] = "查站内体验和所需专业资料"
            if (
                not self.only_knowledge
                and (self.cat or discovery.SHOP.search(self.q) or "://" in self.q)
                and "search_products" not in self.visited
            ):
                jobs[PRODUCT] = "提取商品关键词，调用商品工具并核实候选参考价"
            return jobs
        return {}

    def delegate(self, r, a):
        return planning.delegate(self, a)

    def instruction(self, role, r):
        return planning.instruction(role, self.online, self.web_enabled)

    def context(self, r, t):
        return planning.context(self, r, t)

    def tool_args(self, r, t, tool, args):
        return planning.arguments(self, tool, args)

    def decision_hint(self, r, d):
        return (r.get("result") or {}).get("decisionHint")

    def choose(self, rows, query=""):
        q = (self.q + " " + query).lower()
        keywords = tokens(q + " " + self.preference)

        def score(p):
            name = p["model"].lower()
            weight = (100 if name in q else 0) + (10 if p["brand"].lower() in q else 0)
            weight += sum(
                1
                for t in tokens(
                    p["model"] + " " + p["spec"] + " " + p["description"].split("。")[0]
                )
                if len(t) > 1 and t in keywords
            )
            return (-weight, p["total"], p["id"])

        if self.related:
            rows = [p for p in rows if p.get("subcategory") in self.related]
        elif self.sub and not self.models:
            rows = [p for p in rows if p.get("subcategory") == self.sub]
            if self.term not in self.sub and any(self.term in p["model"] for p in rows):
                rows = [p for p in rows if self.term in p["model"]]
        best = {}
        for p in sorted(rows, key=score):
            details = (
                p["model"]
                + " "
                + p["description"].split("。")[0]
                + " "
                + p.get("subcategory", "")
            )
            if self.memory.no_in_ear and "入耳" in details and "非入耳" not in details:
                continue
            if any(term in details for term in self.memory.avoid):
                continue
            if self.brand and self.brand != p["brand"]:
                continue
            if any(term not in p["description"] for term in self.features):
                continue
            if p["category"] == "床上用品":
                if "双人" in q and not p["spec"].startswith(("200×", "220×")):
                    continue
                if "单人" in q and not p["spec"].startswith("150×"):
                    continue
            if self.specs and not self.specs.issubset(specs(p["spec"])):
                continue
            if self.cap and p["total"] > self.cap:
                continue
            if self.models and p["model"] not in self.models:
                continue
            identity = (p["brand"], p["model"])
            if self.models or re.search("不同门店|不同店铺|同款|比价", self.q):
                identity += (p["spec"], p["shop_name"])
            best.setdefault(identity, p)
        return list(best.values())[:3]

    def execute(self, tool, args, r):
        query = args["query"]

        def include(p):
            return not args["ids"] or str(p["id"]) in args["ids"]

        if self.online and tool == "search_products":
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
        if self.online and tool in ("get_product_detail", "calculate_offers"):
            return [p for p in self.candidates if include(p)]
        if tool == "search_products":
            return self.choose(
                catalog(category=args["category"], listingId=self.ref, uid=self.uid),
                query,
            )
        if tool in ("get_product_detail", "calculate_offers"):
            return self.choose(
                [
                    p
                    for candidate in self.candidates
                    if include(candidate)
                    for p in catalog(listingId=candidate["id"], uid=self.uid)
                ],
                query,
            )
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
        if self.online and tool in ("get_product_detail", "calculate_offers"):
            self.studied.extend(p["id"] for p in items if p["id"] not in self.studied)
        rows = [planning.brief(x) for x in items]
        t["observations"].append(dict(tool=tool, result=rows, args=info["args"]))
        r["evidence"].update({str(row["id"]): row for row in rows})

    def finish(self, r, a):
        return planning.finish(self, r, a)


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
        if r.get("online"):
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
    if market.online and state["state"] == "Completed":
        if market.source_errors and (
            (market.product_attempted and not market.snapshots)
            or not (market.products or market.sources)
        ):
            store.stop(
                rid, "Failed", market.source_errors[0], code="SOURCE_UNAVAILABLE"
            )
            answer = {"text": market.source_errors[0]}
        else:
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
