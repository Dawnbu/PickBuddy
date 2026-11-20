import json
import re
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from buddy.shopping import catalog as local

catalog = json.loads(
    Path(__file__).with_name("catalog.json").read_text(encoding="utf8")
)
products = {p["spec"]: p for p in catalog["products"]}
PRODUCT = "Product Search"
REVIEW = "Review Search"
ROOT = "Coordinator"
permissions = {
    ROOT: set(),
    PRODUCT: {"search_products", "get_product_detail", "calculate_offers"},
    REVIEW: {"search_reviews", "get_review_detail"},
}


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid")
    specs: list[str] = Field(default_factory=list, max_length=4)
    ids: list[str] = Field(default_factory=list, max_length=15)
    query: str = Field("", max_length=150)


def tool_args(r, t, tool, params):
    """Open-ended discovery starts from the user's scene, not guessed model IDs."""
    args = Args.model_validate(params)
    if r.get("catalog"):
        if (
            tool in ("search_products", "search_reviews")
            and t["batch"] == 1
            and not t.get("calls")
        ):
            args.specs = []
        return args.model_dump(exclude_defaults=True)
    if (
        tool in {"search_reviews", "search_products"}
        and r["mode"] == "full"
        and t["batch"] == 1
        and not t.get("calls")
        and not re.search("[甲乙丙]", r["input"])
    ):
        args.specs = []
        if tool == "search_reviews":
            focus = " ".join(r.get("memory_used", []))
            topics = [
                word
                for word in (
                    "户外",
                    "室外",
                    "通话",
                    "地铁",
                    "眼镜",
                    "风噪",
                    "佩戴",
                    "降噪",
                )
                if word in r["input"] + focus and word not in args.query
            ]
            args.query = " ".join([*topics, args.query])[:150].strip()
    return args.model_dump(exclude_defaults=True)


def execute(tool, params, r):
    args = Args.model_validate(params)
    if r.get("catalog"):
        return local.execute(tool, args, r)
    if not set(args.specs) <= products.keys():
        raise ValueError("无效规格")
    specs = args.specs or list(products)
    n = r["needs"]
    if tool in ("search_products", "get_product_detail"):
        if tool == "get_product_detail" and not args.specs:
            raise ValueError()
        if args.query:
            matches = [
                s
                for s in specs
                if products[s]["name"] in args.query
                or args.query in products[s]["name"]
            ]
            if matches:
                specs = matches
        if (
            r["scenario"] == "missing"
            and tool == "search_products"
            and not args.specs
            and "甲" not in args.query
        ):
            specs = [s for s in specs if s != "A"]
        return [
            dict(
                products[s],
                id="P" + s,
                conflict=bool(n["no_in_ear"] and products[s]["in_ear"]),
            )
            for s in specs
        ]
    if tool == "calculate_offers":
        if not args.specs:
            raise ValueError()
        day = "2027-01-02" if r["scenario"] == "expired" else "2026-12-17"
        items = []
        for o in catalog["offers"]:
            if o["spec"] not in specs or not o["stock"]:
                continue
            eligible = n["member"] is True and day < o["valid_until"]
            total = o["price"] + o["ship"] - (o["member_discount"] if eligible else 0)
            items.append(
                dict(
                    o,
                    total=total,
                    applied_discount=o["member_discount"] if eligible else 0,
                    day=day,
                    over=n["budget"] is not None and total > n["budget"] * 100,
                )
            )
        return items
    if tool not in permissions[REVIEW]:
        raise ValueError()
    if r["scenario"] == "outage":
        raise ConnectionError()
    reviews = [
        dict(x)
        for x in catalog["reviews"]
        if x["spec"] in specs and (x["id"] != "R13" or r["scenario"] == "new")
    ]
    if tool == "get_review_detail":
        if not args.ids:
            raise ValueError()
        return [x for x in reviews if x["id"] in args.ids]
    # A topic query can span multiple scenes. A narrow outdoor query never returns indoor tests.
    q = args.query
    scenes = set()
    for key, words in {
        "户外通话": "户外|室外|风噪|有风",
        "佩戴": "夹头|佩戴|眼镜|舒适",
        "主动降噪": "降噪|地铁",
        "室内通话": "室内",
    }.items():
        if re.search(words, q):
            scenes.add(key)
    if not scenes and re.search("通话|麦克风|录音|拾音", q):
        scenes = {"室内通话", "户外通话"}
    if not args.specs and "户外通话" in scenes:
        scenes.add("室内通话")
    found = [
        x
        for x in reviews
        if x["scene"] in scenes
        or (
            not scenes and (not q or q in x["excerpt"] or q in ("全部", "耳机", "口碑"))
        )
    ]
    unique = {}
    for x in found:
        if x["origin"] in unique:
            unique[x["origin"]]["reposts"].append(x["id"])
        else:
            unique[x["origin"]] = dict(x, reposts=[])
    # Keep at least one observation per matching model before filling remaining slots.
    prioritized = {}
    for item in unique.values():
        prioritized.setdefault(item["spec"], item)
    first = list(prioritized.values())
    return (first + [x for x in unique.values() if x not in first])[:8]


def cards(r):
    by_spec = {}
    n = r["needs"]
    for e in r["evidence"].values():
        s = e["spec"]
        if e["id"].startswith("R"):
            continue
        if s not in by_spec:
            product = e.get("product", e) if r.get("catalog") else products[s]
            by_spec[s] = dict(product, offers=[], total=None, reason="")
        item = by_spec[s]
        if "total" in e:
            item["offers"].append(e)
    for item in by_spec.values():
        price = min((o["total"] for o in item["offers"]), default=None)
        item["total"] = price
        if item["in_ear"] and n["no_in_ear"]:
            item["reason"] = "入耳式"
        elif r.get("catalog") and not local.matches(
            item, r["catalog"]["query"] + " " + (n.get("required") or "")
        ):
            item["reason"] = "规格与要求不符"
        elif price is None:
            item["reason"] = (
                "暂无报价" if item.get("batch") == local.REAL else "报价待核实"
            )
        elif n["budget"] is not None and price > 100 * n["budget"]:
            item["reason"] = "超出预算"
    return sorted(by_spec.values(), key=lambda x: (bool(x["reason"]), x["spec"]))


def observe(r, t, items, params):
    for e in items:
        if e["id"] in r["evidence"] and "reposts" in r["evidence"][e["id"]]:
            continue
        r["evidence"][e["id"]] = dict(
            e, source_run=r["id"], task_id=params["tid"], call_id=params["call"]
        )
    t["observations"].append(
        {"tool": params["tool"], "args": params["args"], "result": items}
    )
