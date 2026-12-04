"""The existing Coordinator/child-task runtime with five read-only market tools."""

import json
import re

from buddy.agent.config import defaults
from buddy.agent.runtime import Runtime
from buddy.agent.transient import Transient
from buddy.shopping.tools import PRODUCT, REVIEW, ROOT, permissions

from .criteria import budget, category as category, specs, topic
from .memory import Conversation, history
from .policy import memory_candidate as memory_candidate, rerank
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
        self.names = []
        self.cat, self.sub, self.term = "", "", ""
        self.cap = budget(self.q)
        self.specs = specs(self.q)
        self.features = set(re.findall("纯棉|男装|女装|无芯|有芯", self.q))
        self.brand = ""
        self.preference = preference
        self.products = []
        self.engine = "local-rules"
        self.usage = {}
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
        if not self.external and not self.ref:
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
        return False

    def requires_search(self, r):
        return False

    def missing_jobs(self, r, n):
        return {}

    def delegate(self, r, a):
        return a.jobs

    def instruction(self, role, r):
        return role

    def context(self, r, t):
        return {
            "role": t["role"],
            "已执行": t["observations"],
            "calls": len(t.get("calls", [])),
            "batch": r["batches"],
        }

    def tool_args(self, r, t, tool, args):
        return {"category": self.cat}

    def decision_hint(self, r, d):
        return None

    async def decide(self, instructions, context):
        role = context["role"]
        actions = {
            PRODUCT: ["search_products", "get_product_detail", "calculate_offers"],
            REVIEW: ["search_reviews", "get_review_detail"],
        }
        answer = dict(action="FINISH", text="已核对站内记录")
        if role == ROOT and not context["batch"]:
            if self.external:
                answer["text"] = (
                    "当前仅使用站内资料，无法访问外部链接或检索外站。请提供站内商品或品类。"
                )
            elif self.clarify:
                answer = dict(
                    action="ASK_USER",
                    text="想看哪一类商品？可以补充预算和使用场景，例如“800 元以内的通勤耳机”。",
                )
            elif self.only_knowledge:
                answer = dict(action="DELEGATE", jobs={REVIEW: "仅查询站内授权资料"})
            else:
                answer = dict(
                    action="DELEGATE",
                    jobs={
                        PRODUCT: "核对在售规格和个人到手价",
                        REVIEW: "核对授权内容和使用建议",
                    },
                )
        elif role != ROOT and context["calls"] < len(actions[role]):
            answer = dict(action="CALL_TOOL", tool=actions[role][context["calls"]])
        return json.dumps(answer, ensure_ascii=False), 0

    def choose(self, rows):
        q = self.q.lower()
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
            best.setdefault((p["brand"], p["model"]), p)
        return list(best.values())[:3]

    def execute(self, tool, args, r):
        if tool == "search_products":
            self.candidates = self.choose(
                catalog(category=self.cat, listingId=self.ref, uid=self.uid)
            )
            return self.candidates
        if tool == "get_product_detail":
            return [
                p
                for product in self.candidates
                for p in catalog(listingId=product["id"], uid=self.uid)
            ]
        if tool == "calculate_offers":
            self.products = self.choose(
                [
                    p
                    for product in self.candidates
                    for p in catalog(listingId=product["id"], uid=self.uid)
                ]
            )
            self.products, self.usage = rerank(self.engine, self.q, self.products)
            return self.products
        if tool == "search_reviews":
            self.hits = recall(self.q + " " + self.sub, self.cat)
            if self.sub:
                focused = [p for p in self.hits if self.sub in p["title"]]
                if focused:
                    self.hits = focused
            return self.hits
        if tool == "get_review_detail":
            self.sources = [
                p for p in self.hits if read_post(p["postId"], p["version"])
            ]
            return self.sources
        raise PermissionError()

    def observe(self, r, t, items, info):
        t["observations"].append(dict(result=items, args=info["args"]))
        r["evidence"].update({str(row["id"]): row for row in items})

    def finish(self, r, a):
        if self.external:
            return dict(text=a.text)
        notes = []
        if self.only_knowledge:
            return dict(
                text="\n\n".join(
                    f"[{i + 1}] " + p["excerpt"] for i, p in enumerate(self.sources)
                )
                or "暂时没有可核验的站内文章。",
                sources=self.sources,
                engine="仅知识检索",
            )
        if self.products:
            top = self.products[0]
            notes.append(
                f"优先看 {top['brand']} {top['model']}（{top['spec']}）。{top['shop_name']} 含运费 ¥{top['total'] / 100:g}，适合{top['description'].split('。')[0]}。"
            )
            if top["discount"]:
                notes.append(f"已计入券包中可用的单张优惠 ¥{top['discount'] / 100:g}。")
            if len(self.products) > 1:
                p = self.products[1]
                diff = p["total"] - top["total"]
                notes.append(
                    f"另一个选择是 {p['model']}，{p['description'].split('。')[0]}，比首选"
                    + (
                        f"贵 ¥{diff / 100:g}"
                        if diff > 0
                        else f"省 ¥{-diff / 100:g}"
                        if diff
                        else "同价"
                    )
                    + "。"
                )
            if self.sources:
                text = self.sources[0]["excerpt"].split("\n\n")
                notes.append("选购建议 [1]  " + text[min(len(text) - 1, 1)])
            else:
                notes.append("当前没有可核验的授权文章，无法据此判断使用口碑。")
            notes.append(
                "仅比较站内在售商品，最终库存、运费和可用优惠以确认订单页为准。"
            )
        else:
            notes.append("没有找到符合条件的在售商品，建议调整预算或更换规格。")
        return dict(
            text="\n\n".join(notes),
            products=self.products,
            sources=self.sources,
            category=self.cat,
            budget=self.cap,
            usedMemory=bool(self.preference),
            gaps=r["gaps"],
            engine="站内规则与检索"
            if not self.usage or self.usage.get("degraded")
            else self.engine,
            usage=self.usage,
        )


async def research(b):
    rid = b["rid"]
    response = java.get(f"runs/{rid}/context")
    if response.status_code == 404:
        return None
    r = response.raise_for_status().json()
    with connect() as c:
        event(
            c,
            "run.progress",
            dict(**b, label="正在核对站内报价与授权资料", state="Running"),
        )
        settings = c.execute(
            "SELECT options FROM settings WHERE uid=%s", (r["uid"],)
        ).fetchone()
        policy = c.execute("SELECT options FROM settings WHERE uid=0").fetchone()
        options = (settings or {}).get("options", {})
        epoch, old = history(c, r, options)
    market = Market(r, "")
    market.engine = options.get("model", "local-rules")
    market.memory = Conversation(market, r, options, epoch, old)

    def check():
        java.get(f"runs/{rid}/context").raise_for_status()

    config = defaults()
    if policy:
        config["limits"]["tools"] = policy["options"].get("tools", 8)
    store = Transient(rid, r["question"], ROOT, config, check, lambda label: None)
    market.memory.attach(store.state)
    await Runtime(market, market.decide, store=store).run(rid)
    state = store.state
    answer = state["result"] or dict(
        text=state.get("question") or "站内资料暂不可用，请重试。"
    )
    answer.update(
        memoryAction=market.memory.command in ("save", "forget"),
        usedMemory=bool(state.get("memory_refs")),
        memoryCount=len(state.get("memory_refs", {})),
        recentTurns=len(state.get("recent", [])),
        hasSummary=bool(state.get("summary")),
    )
    return r, state["state"], answer, store.trace, market.memory, state
