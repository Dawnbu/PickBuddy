"""Import the curated model catalog atomically, keeping legacy evidence intact."""

import json
from collections import Counter
from pathlib import Path

from buddy.shopping.catalog import REAL
from buddy.shopping.demo import CATEGORIES, insert_batch


def generate():
    path = Path(__file__).resolve().parents[1] / "data" / "real01_models.jsonl"
    products, specs = [], []
    for line in path.read_text(encoding="utf8").splitlines():
        r = json.loads(line)
        if (
            not r["id"].startswith(REAL + "-")
            or not r["source_url"].startswith("https://")
            or not r["attrs"]
            or r["offers"]
        ):
            raise ValueError(r["id"])
        product = {k: r[k] for k in ("id", "category", "brand", "model", "tier")}
        products.append(dict(product, batch=REAL))
        # A model record represents no particular storage, region or bundle.
        metadata = {k: r[k] for k in ("source_url", "locator", "checked_on", "aliases")}
        specs.append(
            {
                "id": r["id"],
                "product_id": r["id"],
                "variant": "型号资料",
                "attrs": dict(r["attrs"], _catalog=metadata),
            }
        )
    if Counter(p["category"] for p in products) != dict.fromkeys(CATEGORIES, 10):
        raise ValueError("真实目录应包含六类商品，每类十款")
    return {"demo_products": products, "demo_skus": specs}


def seed():
    return insert_batch(REAL, generate())


if __name__ == "__main__":
    print(REAL, "新增", seed())
