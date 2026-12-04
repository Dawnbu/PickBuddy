"""Run python -m scripts.seed_catalog to populate only the local demo tables."""

from datetime import datetime, timedelta

from psycopg.types.json import Jsonb
from sqlalchemy import text

from buddy.core import database as store
from buddy.shopping.catalog import AS_OF as SIMULATED_TIME
from buddy.shopping.catalog import BATCH
from buddy.shopping.demo_material import CONTEXTS, MODELS, TRIALS, variants

AS_OF = datetime.fromisoformat(SIMULATED_TIME)
CATEGORIES = {
    "耳机": "audio",
    "手机": "phone",
    "笔记本": "laptop",
    "平板": "tablet",
    "相机": "camera",
    "扫地机器人": "vacuum",
}
AUTHORS = (
    "林梢",
    "石径",
    "南溪",
    "晓禾",
    "秋野",
    "瓦蓝",
    "小满",
    "安榆",
    "舟舟",
    "文竹",
)


def offers(sku_id, yuan, index, variant):
    freight = 6 if index % 2 else 15
    # The cheapest sticker price isn't always the cheapest delivered price.
    quotes = [
        ("青桥直营", yuan, 0, False, 12 + index, 7),
        ("麦穗商城", yuan - 10, freight, False, 5 + variant, 3),
        ("晴谷会员店", yuan - yuan // 10, 0, True, 3, 2),
    ]
    if index == 0 and variant == 0:
        quotes.extend(
            [
                ("松叶折扣店", yuan // 2, 0, False, 0, 2),
                ("云台特卖", yuan // 3, 0, False, 8, -1),
            ]
        )
    for number, (seller, price, shipping, member, stock, days) in enumerate(quotes, 1):
        yield {
            "id": f"{sku_id}-q{number}",
            "sku_id": sku_id,
            "seller": seller,
            "price_cents": price * 100,
            "shipping_cents": shipping * 100,
            "member_only": member,
            "stock": stock,
            "observed_at": AS_OF - timedelta(days=2 if days < 0 else 0, hours=number),
            "expires_at": AS_OF + timedelta(days=days),
        }


def reviews(sku_id, label, category, index, variant):
    for trial in range(5):
        topic = variant * 5 + trial
        scene, observation, values = TRIALS[category][topic]
        sponsored = topic == 7 and index % 3 == 1
        kind = ("场景测评", "问题反馈", "使用体验", "问题反馈", "选购取舍")[trial]
        published = AS_OF - timedelta(days=15 + index * 7 + topic, hours=topic)
        row = {
            "id": f"{sku_id}-r{trial + 1}",
            "sku_id": sku_id,
            "author": f"模拟作者·{AUTHORS[(topic + index) % 10]}",
            "title": f"{label}｜{scene}",
            "scene": scene,
            "kind": kind,
            "body": f"【模拟{'商业合作' if sponsored else kind}】{label}。"
            + CONTEXTS[category][(index + topic) % 10]
            + observation.format(n=values[index]),
            "sentiment": ("正面", "负面", "正面", "负面", "有取舍")[trial],
            "sponsored": sponsored,
            "published_at": published,
            "origin_id": None,
        }
        yield row
        if index == 0 and topic == 0:
            yield dict(
                row,
                id=f"{sku_id}-copy",
                author="模拟转载站",
                kind="转载",
                title="转载 · " + row["title"],
                origin_id=row["id"],
                published_at=published + timedelta(days=2),
            )


def generate():
    tables = {
        name: []
        for name in ("demo_products", "demo_skus", "demo_offers", "demo_reviews")
    }
    for category, code in CATEGORIES.items():
        models = MODELS[category]
        if len(models) != 10 or len(TRIALS[category]) != 10:
            raise ValueError(f"{category} 型号或场景不完整")
        for i, (brand, model, price, *params) in enumerate(models):
            product_id = f"{BATCH}-{code}-{i + 1:02}"
            tier = "入门" if i < 3 else "主流" if i < 7 else "高端"
            tables["demo_products"].append(
                {
                    "id": product_id,
                    "batch": BATCH,
                    "category": category,
                    "brand": brand,
                    "model": model,
                    "tier": tier,
                }
            )
            for j, (name, premium, attrs) in enumerate(variants(category, i, params)):
                sku_id = f"{product_id}-s{j + 1}"
                tables["demo_skus"].append(
                    {
                        "id": sku_id,
                        "product_id": product_id,
                        "variant": name,
                        "attrs": attrs,
                    }
                )
                tables["demo_offers"].extend(offers(sku_id, price + premium, i, j))
                tables["demo_reviews"].extend(
                    reviews(sku_id, f"{brand} {model} {name}", category, i, j)
                )
    for table, expected in zip(tables, (60, 120, 372, 606), strict=True):
        if (
            len(tables[table]) != expected
            or len({r["id"] for r in tables[table]}) != expected
        ):
            raise ValueError(f"{table} 数量或编号异常")
    return tables


def seed():
    return insert_batch(BATCH, generate())


def insert_batch(batch, tables):
    added = {}
    with store.engine.begin() as conn:
        for table, rows in tables.items():
            # Identifiers come only from the fixed schema above. Never update existing data.
            cols = list(rows[0])
            names = ", ".join(cols)
            params = ", ".join(":" + key for key in cols)
            stmt = text(
                f"INSERT INTO {table} ({names}) VALUES ({params}) ON CONFLICT (id) DO NOTHING"
            )
            values = (
                [dict(r, attrs=Jsonb(r["attrs"])) for r in rows]
                if table == "demo_skus"
                else rows
            )
            added[table] = conn.execute(stmt, values).rowcount
            stored = conn.execute(
                text(f"SELECT {names} FROM {table} WHERE id LIKE :prefix"),
                {"prefix": batch + "-%"},
            ).mappings()
            by_id = {r["id"]: dict(r) for r in stored}
            for row in rows:
                if by_id.get(row["id"]) != row:
                    raise ValueError(f"同编号数据不一致，取消导入 {row['id']}")
            if len(by_id) != len(rows):
                raise ValueError(f"{table} 批次存在未预期数据")
    return added


def main():
    print(BATCH, AS_OF.isoformat(), "新增", seed())
